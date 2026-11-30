from __future__ import annotations

import json
from typing import ClassVar

import paho.mqtt.client as paho
import pytest

from modulair import __main__ as cli
from modulair.config import Config
from modulair.mqtt import MqttPublisher


class FakeInfo:
    def wait_for_publish(self, timeout=None):
        raise RuntimeError("not connected")


class FakeClient:
    instances: ClassVar[list[FakeClient]] = []

    def __init__(self, *args, **kwargs):
        self.published: list[tuple[str, str, int, bool]] = []
        self.will = None
        self.auth = None
        self.subscribed = []
        FakeClient.instances.append(self)

    def username_pw_set(self, user, password):
        self.auth = (user, password)

    def will_set(self, topic, payload, qos, retain):
        self.will = (topic, payload, retain)

    def reconnect_delay_set(self, **kw):
        pass

    def connect_async(self, *a):
        pass

    def loop_start(self):
        pass

    def loop_stop(self):
        pass

    def disconnect(self):
        pass

    def subscribe(self, *a, **kw):
        self.subscribed.append(a)

    def publish(self, topic, payload, qos=0, retain=False):
        self.published.append((topic, payload, qos, retain))
        return FakeInfo()


class RC:
    def __init__(self, failure):
        self.is_failure = failure


@pytest.fixture
def publisher(monkeypatch):
    monkeypatch.setattr(paho, "Client", FakeClient)
    cfg = Config(
        serial_port="/x", mqtt_host="h", mqtt_user="modulair", mqtt_password="pw"
    )
    pub = MqttPublisher(cfg)
    return pub, FakeClient.instances[-1]


def test_lwt_auth_and_no_subscriptions(publisher):
    pub, client = publisher
    pub.start()
    assert client.will == ("modulair/status", "offline", True)
    assert client.auth == ("modulair", "pw")
    assert client.subscribed == []


def test_publishes_retained_discovery_and_availability(publisher):
    pub, client = publisher
    pub.set_discovery({"components": {}})
    pub.set_available(True)
    pub.set_available(True)  # unchanged -> not re-sent
    pub.publish_state("vhp", {"D_Evap": 5.7, "Heater": None})
    topics = [(t, r) for t, _, _, r in client.published]
    assert topics == [
        ("homeassistant/device/cv_modulair/config", True),
        ("modulair/status", True),
        ("modulair/vhp/state", False),
    ]
    assert json.loads(client.published[-1][1]) == {"D_Evap": 5.7, "Heater": None}


def test_reconnect_reasserts_retained_state(publisher):
    pub, client = publisher
    pub.set_discovery({"components": {}})
    pub.set_available(True)
    client.published.clear()
    pub._on_connect(client, None, None, RC(False), None)
    assert [t for t, *_ in client.published] == [
        "homeassistant/device/cv_modulair/config",
        "modulair/status",
    ]
    assert client.published[-1][1] == "online"
    client.published.clear()
    pub._on_connect(client, None, None, RC(True), None)
    pub._on_disconnect(client, None, None, RC(True), None)
    assert client.published == []


def test_stop_publishes_offline(publisher):
    pub, client = publisher
    pub.stop()
    assert client.published[-1][:2] == ("modulair/status", "offline")


def test_cli_dump_all(monkeypatch, capsys, tmp_path):
    env = tmp_path / ".env"
    env.write_text("SERIAL_PORT=/dev/fake\n")
    monkeypatch.delenv("SERIAL_PORT", raising=False)

    class Link:
        def __init__(self, port):
            self.port = port

        def open(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(cli, "PumpLink", Link)
    monkeypatch.setattr(cli, "dump_all", lambda link: {"vhp": {"uid": 1, "fields": {}}})
    assert cli.main(["--env-file", str(env), "dump-all"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["groups"]["vhp"]["uid"] == 1


def test_cli_dump_all_requires_port(monkeypatch):
    monkeypatch.delenv("SERIAL_PORT", raising=False)
    with pytest.raises(SystemExit):
        cli.main(["dump-all"])
