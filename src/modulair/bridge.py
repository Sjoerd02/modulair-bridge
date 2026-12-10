"""Polling loop: pump -> MQTT. Single-threaded, read-only."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any, Protocol

from .config import Config
from .discovery import build_discovery
from .fields import SLOW_FIELDS, SLOW_INTERVAL, convert_group
from .link import LinkError, PumpLink, QueryTimeout
from .protocol import ALL_GROUPS, ProtocolError

log = logging.getLogger(__name__)

OPEN_BACKOFF = (5, 10, 20, 40, 60)


class Publisher(Protocol):
    def set_discovery(self, payload: dict[str, Any]) -> None: ...
    def set_available(self, available: bool) -> None: ...
    def publish_state(self, group: str, values: dict[str, Any]) -> None: ...


class Bridge:
    def __init__(
        self,
        cfg: Config,
        link: PumpLink,
        publisher: Publisher,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.cfg = cfg
        self.link = link
        self.pub = publisher
        self.clock = clock
        self.headers: dict[str, tuple[str, ...]] = {}
        self.failed_rounds = 0
        self._open_failures = 0
        self.build: int | None = None
        self._slow_due: float | None = None  # None: read at the next round
        self._slow_values: dict[str, dict[str, Any]] = {}

    @property
    def expire_after(self) -> int:
        return max(120, int(self.cfg.poll_interval * 4))

    def run(self, stop: threading.Event) -> None:
        # First remove obsolete entities, then retain the clean payload (the
        # publisher queues both until the broker is reachable).
        for include_removed in (True, False):
            self._publish_discovery(include_removed=include_removed)
        while not stop.is_set():
            started = self.clock()
            delay = self.step()
            if delay is None:
                delay = max(0.0, self.cfg.poll_interval - (self.clock() - started))
            stop.wait(delay)
        self.link.close()

    def _publish_discovery(self, include_removed: bool = False) -> None:
        device_info = {"sw_version": f"build {self.build}"} if self.build else None
        self.pub.set_discovery(
            build_discovery(
                self.cfg.base_topic,
                self.cfg.node_id,
                self.cfg.groups,
                self.expire_after,
                device_info=device_info,
                include_removed=include_removed,
            )
        )

    def step(self) -> float | None:
        """One iteration. Returns a delay override (backoff) or None."""
        if not self.link.is_open:
            try:
                self.link.open()
            except LinkError as exc:
                delay = OPEN_BACKOFF[min(self._open_failures, len(OPEN_BACKOFF) - 1)]
                self._open_failures += 1
                log.warning("%s; retry in %ss", exc, delay)
                self.pub.set_available(False)
                return delay
            self._open_failures = 0
            self.headers.clear()

        try:
            ok = self.poll_round()
        except LinkError as exc:
            log.warning("serial link lost: %s", exc)
            self.link.close()
            self.pub.set_available(False)
            return OPEN_BACKOFF[0]

        if ok:
            self.failed_rounds = 0
            self.pub.set_available(True)
        else:
            self.failed_rounds += 1
            log.warning("no valid replies this round (%d in a row)", self.failed_rounds)
            if self.failed_rounds >= self.cfg.watchdog_rounds:
                log.error("watchdog: reopening serial port")
                self.pub.set_available(False)
                self.link.close()
                self.failed_rounds = 0
        return None

    def poll_round(self) -> int:
        """Poll every configured group once. Returns the number of good groups."""
        ok = 0
        for group in self.cfg.groups:
            try:
                if group not in self.headers:
                    self.headers[group] = self.link.read_header(group)
                _uid, raw = self.link.read_values(group, self.headers[group])
            except ProtocolError as exc:
                log.warning("%s: %s (header will be re-read)", group, exc)
                self.headers.pop(group, None)
                continue
            except QueryTimeout as exc:
                log.warning("%s: %s", group, exc)
                continue
            self.pub.publish_state(group, convert_group(group, raw))
            ok += 1
            if group == "device":
                self._note_build(raw.get("Build"))
        if ok:
            self._poll_slow()
        return ok

    def _note_build(self, build: object) -> None:
        """Show the pump firmware build as the device's sw_version."""
        if isinstance(build, int) and build != self.build:
            log.info("pump firmware build %s", build)
            self.build = build
            self._publish_discovery()

    def _poll_slow(self) -> None:
        """Read the rarely changing settings (SLOW_FIELDS) with ^get.

        The pump is asked once per SLOW_INTERVAL, but the last values are
        published every round: state messages are QoS 0 and not retained, so a
        single publish (e.g. at startup, before the broker connection or the
        discovered entity exists) could otherwise be lost for an hour.
        """
        now = self.clock()
        if self._slow_due is None or now >= self._slow_due:
            self._slow_due = now + SLOW_INTERVAL
            for group, field in SLOW_FIELDS:
                try:
                    raw = self.link.read_field(group, field)
                except (ProtocolError, QueryTimeout) as exc:
                    log.warning("%s.%s: %s", group, field, exc)
                    continue
                self._slow_values.setdefault(group, {})[field] = raw
        for group, raw in self._slow_values.items():
            self.pub.publish_state(group, convert_group(group, raw))


def dump_all(link: PumpLink) -> dict[str, Any]:
    """Read every known group once (exploration aid). Read-only."""
    result: dict[str, Any] = {}
    for group in ALL_GROUPS:
        entry: dict[str, Any] = {}
        try:
            header = link.read_header(group)
            uid, raw = link.read_values(group, header)
            entry = {"uid": uid, "fields": raw}
        except (ProtocolError, QueryTimeout) as exc:
            entry = {"error": str(exc)}
        result[group] = entry
    return result
