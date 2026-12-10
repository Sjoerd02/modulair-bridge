from __future__ import annotations

import pytest

from modulair import protocol
from modulair.protocol import ProtocolError


def test_live_vhp_parses(lines):
    header = protocol.parse_header(lines["live_vhp_header"])
    uid, values = protocol.parse_values(lines["live_vhp_values"], header)
    assert uid == 13111300
    assert len(header) == 36
    assert values["O_CmpEnable"] == 1
    assert values["D_Evap"] == 59
    assert values["S_Pmp_MaxSpeed"] == 1000


@pytest.mark.parametrize("group", protocol.ALL_GROUPS)
def test_every_dumped_group_parses(lines, group):
    header = protocol.parse_header(lines[f"dump_{group}_header"])
    _uid, values = protocol.parse_values(lines[f"dump_{group}_values"], header)
    assert list(values) == list(header)


@pytest.mark.parametrize("group", protocol.ALL_GROUPS)
def test_every_fw2080_group_parses(lines, group):
    header = protocol.parse_header(lines[f"fw2080_{group}_header"])
    _uid, values = protocol.parse_values(lines[f"fw2080_{group}_values"], header)
    assert list(values) == list(header)


def test_floats_and_negative_values():
    header = ("nd_slp", "Heater", "Name")
    _uid, values = protocol.parse_values("^1;-1.573548;-835;abc", header)
    assert values == {"nd_slp": -1.573548, "Heater": -835, "Name": "abc"}


def test_trailing_separator_and_crlf_tolerated():
    header = protocol.parse_header("^UID;A;B;\r\n")
    assert header == ("A", "B")
    assert protocol.parse_values("^5;1;2;\r\n", header) == (5, {"A": 1, "B": 2})


def test_leading_whitespace_header():
    assert protocol.parse_header(" ^UID;Failure;I_Enable") == ("Failure", "I_Enable")


@pytest.mark.parametrize(
    "values_line",
    [
        "^13111300;1;0",  # truncated
        "^13111300;" + ";".join(["0"] * 40),  # too long (other group's row)
    ],
)
def test_count_mismatch_rejected(lines, values_line):
    header = protocol.parse_header(lines["live_vhp_header"])
    with pytest.raises(ProtocolError, match="count mismatch"):
        protocol.parse_values(values_line, header)


@pytest.mark.parametrize(
    "line", ["", "UID;A", "^csv header vhp", "^UID", "^UID;A;A", "^UID;A b"]
)
def test_bad_headers_rejected(line):
    with pytest.raises(ProtocolError):
        protocol.parse_header(line)


def test_values_line_detection():
    assert protocol.is_values_line("^856064;1;2")
    assert not protocol.is_values_line("^UID;A")
    assert not protocol.is_values_line("^get vhp.X=1")


def test_get_reply(lines):
    assert protocol.parse_get(lines["live_get_cmp"], "vhp", "O_CmpEnable") == 1
    with pytest.raises(ProtocolError):
        protocol.parse_get("^get vhp.O_PmpEnable=1", "vhp", "O_CmpEnable")


def test_commands_are_read_only_and_validated():
    assert protocol.header_command("vhp") == "^csv header vhp"
    assert protocol.values_command("heat_demand") == "^csv values heat_demand"
    assert protocol.get_command("vhp", "D_Evap") == "^get vhp.D_Evap"
    with pytest.raises(ValueError):
        protocol.get_command("vhp", "X=1")
    with pytest.raises(ValueError):
        protocol.header_command("vhp; ^set")


def test_command_allowlist():
    ok = ["^csv header vhp", "^csv values heat_demand", "^get memory.ControlType"]
    ok.append("^sys buildid")
    for cmd in ok:
        assert protocol.is_allowed_command(cmd), cmd
    for cmd in ["^set vhp.X=1", "^sys reset", "^csv header vhp\n", "^usb reset"]:
        assert not protocol.is_allowed_command(cmd), cmd


def test_error_lines():
    assert protocol.is_error_line("?[L22:E21]\r\n")
    assert not protocol.is_error_line("^UID;A")
