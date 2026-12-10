"""Pure parsing of the Inventum Modul-AIR service protocol (no I/O).

The pump answers plain-text commands on its USB CDC-ACM service port:

    ^csv header <group>   ->  ^UID;Field1;Field2;...
    ^csv values <group>   ->  ^<uid>;v1;v2;...
    ^get <group>.<Field>  ->  ^get <group>.<Field>=<value>

A rejected command is answered with a line starting with "?", for example
"?[L22:E21]" for an unknown field; such a line never contains "error".

Everything here raises ProtocolError on malformed input instead of guessing,
so the caller can discard the reply (and re-fetch the header) rather than
publish values under the wrong field names.
"""

from __future__ import annotations

import re

# All groups the firmware is known to expose.
ALL_GROUPS: tuple[str, ...] = (
    "device",
    "dut",
    "memory",
    "sensor",
    "vhp",
    "dhw",
    "flowheater",
    "thermostat",
    "opentherm",
    "wtwd",
    "heat_demand",
    "power_pulse",
    "sdp",
    "system_check",
    "fan_ctrl",
    "flow_power",
)

# Raw readings at or below this value mean "sensor not fitted" (e.g. -835 for
# the DHW/flowheater probes on a hybrid unit).
ABSENT_RAW_THRESHOLD = -800

Value = int | float | str

_VALUES_RE = re.compile(r"^\^-?\d+;")
_GROUP_RE = re.compile(r"^[a-z_]+$")
_FIELD_RE = re.compile(r"^[A-Za-z0-9_]+$")


# Read-only commands this bridge may send. Everything else is refused before
# it reaches the pump: ^set has no range checks, and several other commands
# (^sys reset, ^memory, ^rtc, ^sup, ^SDP, ...) change or wipe the device.
_ALLOWED_COMMANDS = (
    re.compile(r"^\^csv (header|values) [a-z_]+$"),
    re.compile(r"^\^get [a-z_]+\.[A-Za-z0-9_]+$"),
    re.compile(r"^\^sys buildid$"),
)


class ProtocolError(ValueError):
    """A reply does not have the expected shape."""


class PumpError(ProtocolError):
    """The pump rejected the command (a reply line starting with "?")."""


def is_allowed_command(command: str) -> bool:
    return any(rx.fullmatch(command) for rx in _ALLOWED_COMMANDS)


def is_error_line(line: str) -> bool:
    return line.strip().startswith("?")


def header_command(group: str) -> str:
    _check_group(group)
    return f"^csv header {group}"


def values_command(group: str) -> str:
    _check_group(group)
    return f"^csv values {group}"


def get_command(group: str, field: str) -> str:
    _check_group(group)
    if not _FIELD_RE.match(field):
        raise ValueError(f"invalid field name: {field!r}")
    return f"^get {group}.{field}"


def is_header_line(line: str) -> bool:
    return line.strip().startswith("^UID;")


def is_values_line(line: str) -> bool:
    return bool(_VALUES_RE.match(line.strip()))


def _split(line: str) -> list[str]:
    cells = line.strip().split(";")
    # Tolerate a single trailing separator.
    if len(cells) > 1 and cells[-1] == "":
        cells.pop()
    return [c.strip() for c in cells]


def parse_header(line: str) -> tuple[str, ...]:
    """Parse a `^csv header` reply into the field names (without UID)."""
    cells = _split(line)
    if not cells or cells[0] != "^UID":
        raise ProtocolError(f"not a header line: {line[:60]!r}")
    fields = tuple(cells[1:])
    if not fields:
        raise ProtocolError("header has no fields")
    if any(not _FIELD_RE.match(f) for f in fields):
        raise ProtocolError(f"header has invalid field names: {line[:80]!r}")
    if len(set(fields)) != len(fields):
        raise ProtocolError("header has duplicate field names")
    return fields


def coerce(text: str) -> Value:
    """Convert a raw cell to int, then float, else keep the text."""
    for cast in (int, float):
        try:
            return cast(text)
        except ValueError:
            continue
    return text


def parse_values(line: str, header: tuple[str, ...]) -> tuple[int, dict[str, Value]]:
    """Parse a `^csv values` reply against its header.

    Returns (uid, {field: value}). The field count must match exactly: a
    shorter or longer row means truncation or a reply belonging to another
    command, and is rejected rather than partially mapped.
    """
    if not is_values_line(line):
        raise ProtocolError(f"not a values line: {line[:60]!r}")
    cells = _split(line)
    uid = int(cells[0][1:])
    values = cells[1:]
    if len(values) != len(header):
        raise ProtocolError(
            f"field count mismatch: header {len(header)}, values {len(values)}"
        )
    return uid, {name: coerce(v) for name, v in zip(header, values, strict=True)}


def parse_get(line: str, group: str, field: str) -> Value:
    """Parse a `^get` reply; the echoed key must match the request."""
    prefix = f"^get {group}.{field}="
    stripped = line.strip()
    if not stripped.startswith(prefix):
        raise ProtocolError(f"unexpected ^get reply: {stripped[:60]!r}")
    return coerce(stripped[len(prefix) :])


def _check_group(group: str) -> None:
    if not _GROUP_RE.match(group):
        raise ValueError(f"invalid group name: {group!r}")
