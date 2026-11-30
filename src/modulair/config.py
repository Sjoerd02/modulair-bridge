"""Configuration from environment variables (systemd EnvironmentFile or .env)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .protocol import ALL_GROUPS

DEFAULT_GROUPS = (
    "vhp",
    "opentherm",
    "heat_demand",
    "thermostat",
    "power_pulse",
    "fan_ctrl",
    "sdp",
    "system_check",
    "sensor",
    "device",
)


@dataclass(frozen=True)
class Config:
    serial_port: str
    mqtt_host: str
    mqtt_port: int = 1883
    mqtt_user: str | None = None
    mqtt_password: str | None = None
    base_topic: str = "modulair"
    discovery_prefix: str = "homeassistant"
    node_id: str = "cv_modulair"
    poll_interval: float = 30.0
    groups: tuple[str, ...] = DEFAULT_GROUPS
    serial_timeout: float = 3.0
    watchdog_rounds: int = 3

    def __repr__(self) -> str:  # keep the password out of logs
        return (
            f"Config(serial_port={self.serial_port!r}, mqtt={self.mqtt_user}@"
            f"{self.mqtt_host}:{self.mqtt_port}, base={self.base_topic!r}, "
            f"interval={self.poll_interval}, groups={self.groups})"
        )


def load_env_file(path: Path, env: dict[str, str]) -> None:
    """Minimal KEY=VALUE reader; existing variables win."""
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        env.setdefault(key.strip(), value)


def from_env(env: Mapping[str, str] | None = None) -> Config:
    env = os.environ if env is None else env

    def need(key: str) -> str:
        value = env.get(key, "").strip()
        if not value:
            raise SystemExit(f"missing required setting {key}")
        return value

    groups = tuple(
        g.strip()
        for g in env.get("GROUPS", ",".join(DEFAULT_GROUPS)).split(",")
        if g.strip()
    )
    unknown = [g for g in groups if g not in ALL_GROUPS]
    if unknown:
        raise SystemExit(f"unknown groups in GROUPS: {unknown}")

    return Config(
        serial_port=need("SERIAL_PORT"),
        mqtt_host=need("MQTT_HOST"),
        mqtt_port=int(env.get("MQTT_PORT", "1883")),
        mqtt_user=env.get("MQTT_USER") or None,
        mqtt_password=env.get("MQTT_PASSWORD") or None,
        base_topic=env.get("MQTT_BASE_TOPIC", "modulair"),
        discovery_prefix=env.get("DISCOVERY_PREFIX", "homeassistant"),
        poll_interval=float(env.get("POLL_INTERVAL", "30")),
        groups=groups,
    )
