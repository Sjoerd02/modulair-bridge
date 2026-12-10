from __future__ import annotations

import pytest

from modulair.link import LinkError, QueryTimeout


def test_header_and_values_roundtrip(make_link, lines):
    link, ser = make_link(
        {
            "^csv header vhp": lines["live_vhp_header"].encode() + b"\r\n",
            "^csv values vhp": lines["live_vhp_values"].encode() + b"\r\n",
        }
    )
    header = link.read_header("vhp")
    uid, values = link.read_values("vhp", header)
    assert uid == 13111300 and values["D_Airflow"] == 111
    assert ser.written == ["^csv header vhp", "^csv values vhp"]


def test_reply_split_over_several_reads(make_link, lines):
    raw = lines["live_vhp_header"].encode() + b"\n"
    link, _ = make_link({"^csv header vhp": [raw[:10], b"", raw[10:50], raw[50:]]})
    assert link.read_header("vhp")[0] == "State"


def test_unrelated_lines_are_skipped(make_link, lines):
    reply = (
        b"^csv values vhp\n^get vhp.X=1\n" + lines["live_vhp_values"].encode() + b"\n"
    )
    link, _ = make_link({"^csv values vhp": reply})
    header = tuple(lines["live_vhp_header"].split(";")[1:])
    assert link.read_values("vhp", header)[0] == 13111300


def test_stale_input_is_discarded_before_a_query(make_link, lines):
    link, ser = make_link(
        {"^get vhp.O_CmpEnable": lines["live_get_cmp"].encode() + b"\n"}
    )
    ser.chunks.append(b"^get vhp.O_CmpEnable=0\n")  # late reply from earlier
    assert link.read_field("vhp", "O_CmpEnable") == 1


def test_timeout_when_pump_is_silent(make_link):
    link, _ = make_link({})
    with pytest.raises(QueryTimeout):
        link.read_header("vhp")
    assert link.is_open  # a timeout alone does not drop the port


def test_read_error_closes_link(make_link):
    link, ser = make_link({})
    ser.fail_read = True
    with pytest.raises(LinkError):
        link.read_header("vhp")
    assert not link.is_open and ser.closed


def test_write_error_closes_link(make_link):
    link, ser = make_link({})
    ser.fail_write = True
    with pytest.raises(LinkError):
        link.read_header("vhp")
    assert not link.is_open


def test_query_on_closed_link(make_link):
    link, _ = make_link({})
    link.close()
    with pytest.raises(LinkError):
        link.read_header("vhp")


@pytest.mark.parametrize(
    "command",
    [
        "^set vhp.I_AirflowSetpoint=100",
        "^sys reset",
        "^sys factoryreset",
        "^memory save",
        "^rtc date",
        "^SDP",
        "^errorlog clear",
        "^csv values vhp\n^set vhp.X=1",
        "^get vhp.O_CmpEnable=1",
    ],
)
def test_only_allowlisted_commands_reach_the_pump(make_link, command):
    link, ser = make_link({})
    with pytest.raises(ValueError, match="not allowed"):
        link.query(command, lambda _: True)
    assert ser.written == []


def test_error_reply_fails_fast(make_link):
    from modulair.protocol import PumpError

    link, ser = make_link({"^get memory.DHWMode": b"?[L22:E21]\r\n"})
    with pytest.raises(PumpError, match="L22:E21"):
        link.read_field("memory", "DHWMode")
    assert ser.written == ["^get memory.DHWMode"]


def test_garbage_without_newline_is_bounded(make_link):
    link, _ = make_link({"^csv header vhp": [b"x" * 9000]})
    with pytest.raises(QueryTimeout):
        link.read_header("vhp")
    assert link._buf == b""
