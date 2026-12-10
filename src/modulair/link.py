"""Serial request/response link to the pump's USB service port.

Fixes the main bug of the reference scripts: they slept ~100 ms and read
whatever happened to be buffered, so slow or split replies desynchronised
headers and values. Here every query reads complete lines until one matches
the expected reply shape, or a deadline passes.
"""

from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import Callable
from typing import Protocol

from . import protocol

log = logging.getLogger(__name__)

MAX_LINE = 8192


class LinkError(OSError):
    """The serial port is gone or unusable; the caller should reopen."""


class QueryTimeout(TimeoutError):
    """No matching reply arrived in time."""


class SerialLike(Protocol):
    in_waiting: int

    def read(self, size: int = 1) -> bytes: ...
    def write(self, data: bytes) -> int | None: ...
    def flush(self) -> None: ...
    def reset_input_buffer(self) -> None: ...
    def close(self) -> None: ...


def _open_pyserial(port: str, baudrate: int) -> SerialLike:
    import serial  # imported lazily so tests run without pyserial

    try:
        return serial.Serial(port, baudrate=baudrate, timeout=0.2, write_timeout=2)
    except (serial.SerialException, OSError) as exc:
        raise LinkError(f"cannot open {port}: {exc}") from exc


class PumpLink:
    def __init__(
        self,
        port: str,
        baudrate: int = 57600,
        timeout: float = 3.0,
        opener: Callable[[str, int], SerialLike] = _open_pyserial,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self._opener = opener
        self._clock = clock
        self._ser: SerialLike | None = None
        self._buf = b""

    @property
    def is_open(self) -> bool:
        return self._ser is not None

    def open(self) -> None:
        self.close()
        self._ser = self._opener(self.port, self.baudrate)
        self._buf = b""
        self._discard_input()
        log.info("serial port %s open", self.port)

    def close(self) -> None:
        if self._ser is not None:
            with contextlib.suppress(Exception):
                self._ser.close()
            self._ser = None
            log.info("serial port %s closed", self.port)

    # -- high level -----------------------------------------------------------

    def read_header(self, group: str) -> tuple[str, ...]:
        line = self.query(protocol.header_command(group), protocol.is_header_line)
        return protocol.parse_header(line)

    def read_values(
        self, group: str, header: tuple[str, ...]
    ) -> tuple[int, dict[str, protocol.Value]]:
        line = self.query(protocol.values_command(group), protocol.is_values_line)
        return protocol.parse_values(line, header)

    def read_field(self, group: str, field: str) -> protocol.Value:
        prefix = f"^get {group}.{field}="
        line = self.query(
            protocol.get_command(group, field), lambda s: s.startswith(prefix)
        )
        return protocol.parse_get(line, group, field)

    # -- low level ------------------------------------------------------------

    def query(self, command: str, accept: Callable[[str], bool]) -> str:
        """Send one command and return the first reply line that `accept`s."""
        if not protocol.is_allowed_command(command):
            # Hard guard: this daemon is read-only by design, so only a short
            # allowlist of read commands may reach the pump.
            raise ValueError(f"command not allowed: {command!r}")
        ser = self._require()
        self._discard_input()
        try:
            ser.write(command.encode("ascii") + b"\n")
            ser.flush()
        except Exception as exc:
            self.close()
            raise LinkError(f"write failed: {exc}") from exc

        deadline = self._clock() + self.timeout
        while self._clock() < deadline:
            line = self._read_line()
            if line is None:
                continue
            if accept(line):
                return line
            if protocol.is_error_line(line):
                raise protocol.PumpError(f"pump rejected {command!r}: {line.strip()!r}")
            log.debug("skipping unrelated line for %r: %.80r", command, line)
        raise QueryTimeout(f"no reply to {command!r} within {self.timeout}s")

    def _require(self) -> SerialLike:
        if self._ser is None:
            raise LinkError("serial port not open")
        return self._ser

    def _discard_input(self) -> None:
        ser = self._require()
        try:
            ser.reset_input_buffer()
        except Exception as exc:
            self.close()
            raise LinkError(f"reset failed: {exc}") from exc
        self._buf = b""

    def _read_line(self) -> str | None:
        """Return one complete line, or None if none arrived within the read timeout."""
        if b"\n" not in self._buf:
            ser = self._require()
            try:
                chunk = ser.read(max(1, ser.in_waiting))
            except Exception as exc:
                self.close()
                raise LinkError(f"read failed: {exc}") from exc
            self._buf += chunk
            if len(self._buf) > MAX_LINE and b"\n" not in self._buf:
                log.warning("dropping %d bytes without newline", len(self._buf))
                self._buf = b""
            if b"\n" not in self._buf:
                return None
        raw, self._buf = self._buf.split(b"\n", 1)
        text = raw.decode("ascii", errors="replace").strip("\r\x00 ")
        return text or None
