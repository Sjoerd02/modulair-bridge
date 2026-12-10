from __future__ import annotations

from dataclasses import replace

import pytest

from modulair.bridge import Bridge, dump_all
from modulair.config import Config, from_env, load_env_file
from modulair.link import LinkError, PumpLink
from tests.conftest import FakeClock, FakeSerial


class RecordingPublisher:
    def __init__(self) -> None:
        self.states: list[tuple[str, dict]] = []
        self.available: list[bool] = []
        self.discovery = None
        self.discoveries: list[dict] = []

    def set_discovery(self, payload):
        self.discovery = payload
        self.discoveries.append(payload)

    def set_available(self, available):
        self.available.append(available)

    def publish_state(self, group, values):
        self.states.append((group, values))


CFG = Config(serial_port="/dev/fake", mqtt_host="broker", groups=("vhp", "power_pulse"))


def _replies(lines, *groups):
    out = {}
    for g in groups:
        out[f"^csv header {g}"] = lines[f"dump_{g}_header"].encode() + b"\n"
        out[f"^csv values {g}"] = lines[f"dump_{g}_values"].encode() + b"\n"
    return out


def _bridge(replies, opener=None, cfg=CFG):
    ser = FakeSerial(replies)
    link = PumpLink(
        cfg.serial_port, opener=opener or (lambda *_: ser), clock=FakeClock()
    )
    pub = RecordingPublisher()
    return Bridge(cfg, link, pub, clock=FakeClock()), ser, pub


def test_round_publishes_all_groups_and_goes_online(lines):
    bridge, ser, pub = _bridge(_replies(lines, "vhp", "power_pulse"))
    assert bridge.step() is None
    assert [g for g, _ in pub.states] == ["vhp", "power_pulse"]
    assert pub.states[0][1]["D_Evap"] == 5.7
    assert pub.available == [True]
    # Headers are cached: the second round only asks for values.
    ser.written.clear()
    bridge.step()
    assert ser.written == ["^csv values vhp", "^csv values power_pulse"]


def test_header_is_refetched_after_count_mismatch(lines):
    replies = _replies(lines, "vhp", "power_pulse")
    bridge, ser, _pub = _bridge(replies)
    bridge.step()
    ser.replies["^csv values vhp"] = b"^13111300;1;2;3\n"  # firmware changed?
    bridge.step()
    assert "vhp" not in bridge.headers
    ser.written.clear()
    ser.replies["^csv values vhp"] = replies["^csv values vhp"]
    bridge.step()
    assert ser.written[0] == "^csv header vhp"


def test_silent_pump_triggers_watchdog(lines):
    bridge, ser, pub = _bridge({})
    for _ in range(CFG.watchdog_rounds):
        bridge.step()
    assert pub.available == [False]
    assert not bridge.link.is_open and ser.closed


def test_partial_round_still_online(lines):
    bridge, _, pub = _bridge(_replies(lines, "vhp"))
    bridge.step()
    assert [g for g, _ in pub.states] == ["vhp"]
    assert pub.available == [True]


def test_port_vanishes_and_comes_back(lines):
    """The CV controller cuts the pump's power: ttyACM0 disappears for minutes."""
    replies = _replies(lines, "vhp", "power_pulse")
    present = {"yes": True}
    sers: list[FakeSerial] = []

    def opener(*_):
        if not present["yes"]:
            raise LinkError("cannot open /dev/fake: no such device")
        sers.append(FakeSerial(replies))
        return sers[-1]

    bridge, _, pub = _bridge(replies, opener=opener)
    bridge.step()
    assert pub.available == [True]

    sers[-1].fail_read = True
    present["yes"] = False
    assert bridge.step() == 5  # link lost -> offline, short retry
    assert pub.available[-1] is False
    delays = [bridge.step() for _ in range(6)]
    assert delays == [5, 10, 20, 40, 60, 60]  # open backoff, capped

    present["yes"] = True
    assert bridge.step() is None
    assert pub.available[-1] is True
    assert bridge.headers  # re-read after reconnect


def test_run_publishes_discovery_and_stops(lines):
    import threading

    bridge, _, pub = _bridge(_replies(lines, "vhp", "power_pulse"))
    stop = threading.Event()
    pub.publish_state = lambda g, v: stop.set()  # stop after the first state
    bridge.run(stop)
    assert pub.discovery is not None
    assert not bridge.link.is_open
    # Removal stubs first, then the clean payload that stays retained.
    first, last = pub.discoveries
    assert {"p": "sensor"} in first["components"].values()
    assert {"p": "sensor"} not in last["components"].values()
    assert pub.discovery is last


def test_dump_all_reports_errors_per_group(lines):
    ser = FakeSerial(_replies(lines, "vhp"))
    link = PumpLink("/dev/fake", opener=lambda *_: ser, clock=FakeClock())
    link.open()
    out = dump_all(link)
    assert out["vhp"]["uid"] == 13111300
    assert "error" in out["dhw"]
    assert not any(c.startswith("^set") for c in ser.written)


def test_config_from_env(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nSERIAL_PORT=/dev/x\nMQTT_HOST=h\n"
        "MQTT_PASSWORD='s3cr=t'\nGROUPS=vhp,sdp\n"
    )
    env: dict[str, str] = {"MQTT_HOST": "override"}
    load_env_file(env_file, env)
    cfg = from_env(env)
    assert cfg.mqtt_host == "override"
    assert cfg.mqtt_password == "s3cr=t"
    assert cfg.groups == ("vhp", "sdp")
    assert "s3cr" not in repr(cfg)


@pytest.mark.parametrize(
    "env",
    [{"MQTT_HOST": "h"}, {"SERIAL_PORT": "/x", "MQTT_HOST": "h", "GROUPS": "nope"}],
)
def test_config_errors(env):
    with pytest.raises(SystemExit):
        from_env(env)


def test_expire_after_scales_with_interval():
    bridge, _, _ = _bridge({}, cfg=replace(CFG, poll_interval=60))
    assert bridge.expire_after == 240


def test_slow_settings_are_read_once_per_interval(lines):
    replies = _replies(lines, "vhp", "power_pulse")
    replies["^get memory.ControlType"] = b"^get memory.ControlType=0\n"
    replies["^get memory.UserVHPOn"] = b"^get memory.UserVHPOn=1\n"
    bridge, ser, pub = _bridge(replies)
    bridge.step()
    assert ("memory", {"ControlType": 0, "UserVHPOn": 1}) in pub.states
    ser.written.clear()
    pub.states.clear()
    bridge.step()  # within the hour: no ^get, but the values are re-published
    assert not any(c.startswith("^get") for c in ser.written)
    assert ("memory", {"ControlType": 0, "UserVHPOn": 1}) in pub.states


def test_pump_build_becomes_sw_version(lines):
    cfg = replace(CFG, groups=("vhp", "device"))
    replies = _replies(lines, "vhp")
    replies["^csv header device"] = lines["fw2080_device_header"].encode() + b"\n"
    replies["^csv values device"] = lines["fw2080_device_values"].encode() + b"\n"
    bridge, _ser, pub = _bridge(replies, cfg=cfg)
    bridge.step()
    assert bridge.build == 2080
    assert pub.discovery["device"]["sw_version"] == "build 2080"
    published = len(pub.discoveries)
    bridge.step()  # same build: no new discovery
    assert len(pub.discoveries) == published
