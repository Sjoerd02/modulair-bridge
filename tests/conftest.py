from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def lines() -> dict[str, str]:
    """Real replies from our own pump: build 1952 (21-11-2026) and 2080 (30-11-2026)."""
    return json.loads((FIXTURES / "replies.json").read_text(encoding="utf-8"))


class FakeSerial:
    """Scripted serial port: maps a command to the reply bytes it produces."""

    def __init__(self, replies: dict[str, bytes | list[bytes]] | None = None) -> None:
        self.replies = dict(replies or {})
        self.written: list[str] = []
        self.pending = b""
        self.chunks: list[bytes] = []
        self.closed = False
        self.fail_read = False
        self.fail_write = False

    @property
    def in_waiting(self) -> int:
        return len(self.chunks[0]) if self.chunks else 0

    def write(self, data: bytes) -> int:
        if self.fail_write:
            raise OSError("device disconnected")
        cmd = data.decode().rstrip("\n")
        self.written.append(cmd)
        reply = self.replies.get(cmd, b"")
        # A list delivers the reply in several chunks (split reads).
        self.chunks.extend(reply if isinstance(reply, list) else [reply])
        return len(data)

    def flush(self) -> None:
        pass

    def read(self, size: int = 1) -> bytes:
        if self.fail_read:
            raise OSError("device disconnected")
        while self.chunks:
            chunk = self.chunks.pop(0)
            if chunk:
                return chunk
        return b""

    def reset_input_buffer(self) -> None:
        self.chunks.clear()

    def close(self) -> None:
        self.closed = True


class FakeClock:
    def __init__(self, step: float = 0.25) -> None:
        self.now = 0.0
        self.step = step

    def __call__(self) -> float:
        self.now += self.step
        return self.now


@pytest.fixture
def make_link() -> Callable[..., tuple[object, FakeSerial]]:
    from modulair.link import PumpLink

    def factory(replies: dict[str, bytes | list[bytes]] | None = None):
        ser = FakeSerial(replies)
        link = PumpLink(
            "/dev/fake", timeout=3.0, opener=lambda *_: ser, clock=FakeClock()
        )
        link.open()
        return link, ser

    return factory
