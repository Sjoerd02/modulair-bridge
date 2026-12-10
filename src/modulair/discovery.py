"""Home Assistant MQTT device-based discovery payload (pure, no I/O)."""

from __future__ import annotations

from typing import Any

from . import __version__
from .fields import FIELDS, REMOVED, SLOW_GROUPS, SLOW_INTERVAL, FieldSpec


def state_topic(base: str, group: str) -> str:
    return f"{base}/{group}/state"


def availability_topic(base: str) -> str:
    return f"{base}/status"


def discovery_topic(prefix: str, node_id: str) -> str:
    return f"{prefix}/device/{node_id}/config"


def _component(spec: FieldSpec, base: str, expire_after: int) -> dict[str, Any]:
    comp: dict[str, Any] = {
        "p": spec.platform,
        "unique_id": spec.unique_id,
        "default_entity_id": spec.entity_id,
        "name": spec.name,
        "state_topic": state_topic(base, spec.group),
        # JSON null renders as "None", which HA maps to unknown.
        "value_template": f"{{{{ value_json.get('{spec.field}') }}}}",
        # Settings are only re-read every SLOW_INTERVAL, so they may age longer.
        "expire_after": (
            max(expire_after, 3 * SLOW_INTERVAL)
            if spec.group in SLOW_GROUPS
            else expire_after
        ),
    }
    if spec.platform == "binary_sensor":
        comp["payload_on"] = "1"
        comp["payload_off"] = "0"
    if spec.unit:
        comp["unit_of_measurement"] = spec.unit
    if spec.device_class:
        comp["device_class"] = spec.device_class
    if spec.state_class:
        comp["state_class"] = spec.state_class
    if spec.platform == "sensor" and spec.precision is not None:
        comp["suggested_display_precision"] = spec.precision
    if spec.icon:
        comp["icon"] = spec.icon
    if spec.diagnostic:
        comp["entity_category"] = "diagnostic"
    if not spec.enabled:
        comp["enabled_by_default"] = False
    return comp


def build_discovery(
    base: str,
    node_id: str,
    groups: tuple[str, ...],
    expire_after: int,
    device_info: dict[str, Any] | None = None,
    include_removed: bool = False,
) -> dict[str, Any]:
    """One device with a component per known field of the polled groups.

    With include_removed, the components in REMOVED are added with only their
    platform key, which makes Home Assistant delete those entities.
    """
    components: dict[str, Any] = {}
    if include_removed:
        components.update(
            {unique_id: {"p": platform} for platform, unique_id in REMOVED}
        )
    components.update(
        {
            spec.unique_id: _component(spec, base, expire_after)
            for spec in FIELDS
            if spec.group in groups or spec.group in SLOW_GROUPS
        }
    )
    device: dict[str, Any] = {
        "identifiers": [node_id],
        "name": "CV ModulAir",
        "manufacturer": "Inventum",
        "model": "Modul-AIR",
        "suggested_area": "CV",
    }
    if device_info:
        device.update(device_info)
    return {
        "device": device,
        "origin": {"name": "modulair-bridge", "sw_version": __version__},
        "availability_topic": availability_topic(base),
        "payload_available": "online",
        "payload_not_available": "offline",
        "components": components,
    }
