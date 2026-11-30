from __future__ import annotations

import json
import re

from modulair import protocol
from modulair.config import DEFAULT_GROUPS
from modulair.discovery import build_discovery
from modulair.fields import BY_GROUP, E_TOTAL, FIELDS, REMOVED, convert_group


def _parsed(lines, group, prefix="dump"):
    header = protocol.parse_header(lines[f"{prefix}_{group}_header"])
    return protocol.parse_values(lines[f"{prefix}_{group}_values"], header)[1]


def test_scaling_on_live_vhp(lines):
    out = convert_group("vhp", _parsed(lines, "vhp"))
    assert out["D_Evap"] == 5.7
    assert out["D_Airin"] == 18.7
    assert out["D_Water"] == 2.23  # mbar -> bar
    assert out["O_FanPwm"] == 42.3
    assert out["O_CmpEnable"] == 1
    assert out["I_CmpOverwrite"] == 0  # unknown fields pass through raw


def test_absent_sensor_becomes_none():
    out = convert_group("vhp", {"D_Evap": -835, "D_Airflow": -835})
    assert out["D_Evap"] is None
    assert out["D_Airflow"] == -835  # sentinel only applies to temperatures


def test_every_spec_matches_a_real_field(lines):
    # Specs target the current pump firmware (build 2080).
    for group, specs in BY_GROUP.items():
        fields = set(convert_group(group, _parsed(lines, group, "fw2080")))
        missing = set(specs) - fields
        assert not missing, f"{group}: {missing}"


def test_removed_fields_are_gone_in_fw2080(lines):
    for platform, unique_id in REMOVED:
        group = unique_id.split("_")[2]
        fields = {f.lower() for f in _parsed(lines, group, "fw2080")}
        assert unique_id.split(f"{group}_", 1)[1] not in fields
        assert platform in ("sensor", "binary_sensor")
    assert not {s.unique_id for s in FIELDS} & {u for _, u in REMOVED}


def test_device_energy_counters_in_kwh(lines):
    raw = _parsed(lines, "device", "fw2080")
    out = convert_group("device", raw)
    parts = raw["Ecmp"] + raw["Epmp"] + raw["Efan"] + raw["Ech_aux"] + raw["Edhw_aux"]
    assert out[E_TOTAL] == round(parts / 3_600_000, 2)
    assert out["Qvhp"] == round(raw["Qvhp"] / 3_600_000, 1)
    assert 34_000 < out["Qvhp"] < 35_000  # lifetime heat on 30-11-2026
    assert 2.0 < out["Qvhp"] / out[E_TOTAL] < 6.0  # plausible lifetime COP
    assert out["Ecmp"] == round(raw["Ecmp"] / 3_600_000, 2)


def test_energy_total_skipped_when_a_part_is_missing():
    out = convert_group("device", {"Ecmp": 10, "Epmp": 5})
    assert E_TOTAL not in out
    assert convert_group("vhp", {"Ecmp": 1}) == {"Ecmp": 1}


def test_entity_ids_follow_convention():
    seen = set()
    for spec in FIELDS:
        assert re.fullmatch(
            r"(sensor|binary_sensor)\.cv_modulair_[a-z0-9_]+", spec.entity_id
        )
        assert spec.entity_id not in seen
        seen.add(spec.entity_id)
    assert len({s.unique_id for s in FIELDS}) == len(FIELDS)


def test_discovery_payload():
    payload = build_discovery("modulair", "cv_modulair", DEFAULT_GROUPS, 120)
    comps = payload["components"]
    assert payload["availability_topic"] == "modulair/status"
    assert payload["device"]["name"] == "CV ModulAir"
    cmp = comps["cv_modulair_vhp_o_cmpenable"]
    assert cmp["p"] == "binary_sensor"
    assert cmp["default_entity_id"] == "binary_sensor.cv_modulair_compressor"
    assert cmp["state_topic"] == "modulair/vhp/state"
    assert cmp["payload_on"] == "1"
    evap = comps["cv_modulair_vhp_d_evap"]
    assert evap["unit_of_measurement"] == "°C"
    assert evap["value_template"] == "{{ value_json.get('D_Evap') }}"
    assert evap["expire_after"] == 120
    # Nothing that could be used to control the pump.
    blob = json.dumps(payload)
    assert "command_topic" not in blob and "^set" not in blob
    assert all(c["p"] in ("sensor", "binary_sensor") for c in comps.values())


def test_discovery_removal_stubs():
    plain = build_discovery("modulair", "cv_modulair", DEFAULT_GROUPS, 120)
    cleanup = build_discovery(
        "modulair", "cv_modulair", DEFAULT_GROUPS, 120, include_removed=True
    )
    for platform, unique_id in REMOVED:
        assert unique_id not in plain["components"]
        assert cleanup["components"][unique_id] == {"p": platform}
    assert set(cleanup["components"]) - set(plain["components"]) == {
        u for _, u in REMOVED
    }


def test_discovery_only_for_polled_groups():
    payload = build_discovery("modulair", "cv_modulair", ("vhp",), 120)
    assert {c["state_topic"] for c in payload["components"].values()} == {
        "modulair/vhp/state"
    }
