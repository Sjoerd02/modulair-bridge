"""MQTT publisher (paho-mqtt 2.x). Publishes only; never subscribes."""

from __future__ import annotations

import contextlib
import json
import logging
import threading
from typing import Any

from .config import Config
from .discovery import availability_topic, discovery_topic, state_topic

log = logging.getLogger(__name__)


class MqttPublisher:
    def __init__(self, cfg: Config) -> None:
        import paho.mqtt.client as mqtt

        self._cfg = cfg
        self._lock = threading.Lock()
        self._available = False
        self._discovery: dict[str, Any] | None = None
        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"{cfg.node_id}-bridge",
        )
        if cfg.mqtt_user:
            self._client.username_pw_set(cfg.mqtt_user, cfg.mqtt_password)
        self._client.will_set(
            availability_topic(cfg.base_topic), "offline", qos=1, retain=True
        )
        self._client.reconnect_delay_set(min_delay=1, max_delay=60)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect

    # -- lifecycle --------------------------------------------------------------

    def start(self) -> None:
        # connect_async + loop_start keeps retrying in the background, so the
        # daemon also starts when the broker is down.
        self._client.connect_async(self._cfg.mqtt_host, self._cfg.mqtt_port, 60)
        self._client.loop_start()

    def stop(self) -> None:
        info = self._client.publish(
            availability_topic(self._cfg.base_topic), "offline", qos=1, retain=True
        )
        # Not connected: the broker publishes the LWT instead.
        with contextlib.suppress(RuntimeError, ValueError):
            info.wait_for_publish(timeout=3)
        self._client.disconnect()
        self._client.loop_stop()

    # -- publishing ---------------------------------------------------------------

    def set_discovery(self, payload: dict[str, Any]) -> None:
        with self._lock:
            self._discovery = payload
        self._publish_discovery()

    def set_available(self, available: bool) -> None:
        with self._lock:
            changed = available != self._available
            self._available = available
        if changed:
            log.info("availability -> %s", "online" if available else "offline")
            self._publish_availability()

    def publish_state(self, group: str, values: dict[str, Any]) -> None:
        self._client.publish(
            state_topic(self._cfg.base_topic, group),
            json.dumps(values, separators=(",", ":")),
            qos=0,
            retain=False,
        )

    # -- internals ----------------------------------------------------------------

    def _publish_discovery(self) -> None:
        with self._lock:
            payload = self._discovery
        if payload is None:
            return
        self._client.publish(
            discovery_topic(self._cfg.discovery_prefix, self._cfg.node_id),
            json.dumps(payload, separators=(",", ":")),
            qos=1,
            retain=True,
        )

    def _publish_availability(self) -> None:
        with self._lock:
            state = "online" if self._available else "offline"
        self._client.publish(
            availability_topic(self._cfg.base_topic), state, qos=1, retain=True
        )

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            log.error("MQTT connect failed: %s", reason_code)
            return
        log.info("MQTT connected to %s:%s", self._cfg.mqtt_host, self._cfg.mqtt_port)
        # Re-assert retained state after every (re)connect; the broker may have
        # published our LWT while we were away.
        self._publish_discovery()
        self._publish_availability()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        log.warning("MQTT disconnected: %s", reason_code)
