"""MQTT and HTTP transports for the simulator (same payloads, two delivery paths)."""
from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.request

import paho.mqtt.client as mqtt

from simulated_sensor import DeviceConfig


class MqttTransport:
    """One MQTT connection per simulated device (own client id + last will), like real nodes."""

    def __init__(self, host="localhost", port=1883, prefix="ecosmart", username=None, password=None, tls=False, ca_certs=None, qos=1):
        self.host, self.port, self.prefix, self.qos = host, port, prefix, qos
        self.username, self.password, self.tls, self.ca_certs = username, password, tls, ca_certs
        self.clients: dict[str, mqtt.Client] = {}
        self.commands: list[tuple[str, dict]] = []

    def _client(self, cfg: DeviceConfig, will: dict | None = None) -> mqtt.Client:
        if cfg.device_id in self.clients:
            return self.clients[cfg.device_id]
        c = mqtt.Client(callback_api_version=mqtt.CallbackAPIVersion.VERSION2, client_id=f"{cfg.device_id}-sim")
        if self.username:
            c.username_pw_set(self.username, self.password)
        elif cfg.device_id:
            c.username_pw_set(cfg.device_id, self.password)  # per-device broker account (see iot/mqtt/README.md)
        if self.tls:
            c.tls_set(ca_certs=self.ca_certs, cert_reqs=ssl.CERT_REQUIRED)
        if will:
            c.will_set(self.topic(cfg, "status"), json.dumps(will), qos=1)

        def on_message(_c, _u, msg):
            try:
                self.commands.append((cfg.device_id, json.loads(msg.payload)))
            except ValueError:
                pass

        c.on_message = on_message
        c.connect(self.host, self.port, keepalive=30)
        c.loop_start()
        c.subscribe(f"{self.prefix}/devices/{cfg.device_id}/commands", qos=1)
        self.clients[cfg.device_id] = c
        return c

    def topic(self, cfg: DeviceConfig, kind: str) -> str:
        return f"{self.prefix}/{cfg.topic_base}/{kind}"

    def connect(self, cfg: DeviceConfig, will: dict | None = None):
        self._client(cfg, will)

    def send(self, cfg: DeviceConfig, kind: str, payload: dict) -> dict:
        info = self._client(cfg).publish(self.topic(cfg, kind), json.dumps(payload), qos=self.qos)
        info.wait_for_publish(timeout=5)
        return {"published": info.is_published(), "topic": self.topic(cfg, kind)}

    def disconnect(self, cfg: DeviceConfig, graceful=True):
        """graceful=False simulates a power cut: the broker publishes the last will."""
        c = self.clients.pop(cfg.device_id, None)
        if not c:
            return
        if graceful:
            c.disconnect()
        else:
            sock = c.socket()  # abrupt socket close (power cut) -> broker publishes the last will
            if sock:
                sock.close()
        c.loop_stop()

    def close(self):
        for c in list(self.clients.values()):
            c.disconnect()
            c.loop_stop()
        self.clients.clear()


class HttpTransport:
    """POST /api/iot/ingest/ with X-Device-Id / X-Device-Key (key from devices.local.json)."""

    def __init__(self, base_url="http://127.0.0.1:8000"):
        self.base_url = base_url.rstrip("/")
        self.commands = []

    def connect(self, cfg, will=None):
        if not cfg.api_key:
            raise SystemExit(f"{cfg.device_id}: no api_key – run `manage.py seed_demo` or rotate the key in the dashboard")

    def send(self, cfg: DeviceConfig, kind: str, payload: dict) -> dict:
        if kind == "alerts":
            return {"skipped": "alerts are MQTT-only"}
        path = "/api/iot/ingest/" if kind == "telemetry" else "/api/iot/ingest/status/"
        req = urllib.request.Request(
            self.base_url + path, data=json.dumps(payload).encode(), method="POST",
            headers={"Content-Type": "application/json", "X-Device-Id": cfg.device_id, "X-Device-Key": cfg.api_key or ""},
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return {"status": res.status, **json.loads(res.read() or b"{}")}
        except urllib.error.HTTPError as e:
            body = e.read()
            try:
                return {"status": e.code, **json.loads(body)}
            except ValueError:
                return {"status": e.code, "body": body[:200].decode(errors="replace")}

    def disconnect(self, cfg, graceful=True):
        pass

    def close(self):
        pass


def wait(seconds: float):
    time.sleep(seconds)
