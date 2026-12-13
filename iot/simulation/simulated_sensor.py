"""Software model of an ECOSMART smart bin (ultrasonic + load cell + temperature).

Produces exactly the same JSON payload as the ESP32 firmware
(iot/firmware/ecosmart_bin_node), so the backend cannot tell a simulated node from
a physical one except by the ``mode`` field. Clearly identified as SIMULATED.
"""
from __future__ import annotations

import json
import math
import random
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

DENSITY = {"PERISHABLE": 0.55, "NON_PERISHABLE": 0.30}  # share of max weight reached when 100 % full


@dataclass
class DeviceConfig:
    device_id: str
    bin_id: str
    zone_id: str
    waste_type: str
    category: str = "HOUSEHOLD"
    height_cm: float = 60.0
    max_weight_kg: float = 40.0
    api_key: str | None = None

    @property
    def topic_base(self):
        return f"zones/{self.zone_id}/bins/{self.bin_id}"


def load_devices(path: str | Path) -> list[DeviceConfig]:
    """Load devices.local.json written by ``manage.py seed_demo`` (contains HTTP keys; git-ignored)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    out = []
    for d in data["devices"]:
        out.append(DeviceConfig(
            device_id=d["device_id"], bin_id=d["bin_id"], zone_id=d["zone_id"], waste_type=d["waste_type"],
            category=d.get("category", "HOUSEHOLD"), height_cm=float(d.get("height_cm", 60)),
            max_weight_kg=float(d.get("max_weight_kg", 40)), api_key=d.get("api_key"),
        ))
    return out


@dataclass
class SimulatedBin:
    cfg: DeviceConfig
    fill_percent: float = 0.0
    temperature_c: float = 25.0
    battery: float = 100.0
    noise_cm: float = 0.4
    seq: int = 0
    boot: str = field(default_factory=lambda: uuid.uuid4().hex[:6])

    # ---- physical model
    def add_waste(self, percent: float):
        self.fill_percent = max(0.0, min(100.0, self.fill_percent + percent))
        if self.cfg.waste_type == "PERISHABLE":  # decomposition warms perishable waste slightly
            self.temperature_c = min(40.0, self.temperature_c + percent * 0.03)
        self.battery = max(5.0, self.battery - 0.05)

    # ---- solar power model (6 V panel + charger + 18650 battery, like the firmware kit)
    def solar_voltage(self, when=None) -> float:
        """Panel voltage: sine curve from 06:00 to 18:00 Kigali time (UTC+2), 0 at night, random clouds."""
        when = when or datetime.now(timezone.utc)
        hour = (when.hour + 2 + when.minute / 60) % 24
        if not 6 <= hour <= 18:
            return 0.0
        return round(6.4 * math.sin(math.pi * (hour - 6) / 12) * random.uniform(0.65, 1.0), 2)

    def power_info(self, when=None) -> dict:
        solar = self.solar_voltage(when)
        charging = solar > 4.5
        # charge by day, drain slowly at night (each report)
        self.battery = min(100.0, self.battery + 0.4) if charging else max(5.0, self.battery - 0.03)
        b = int(self.battery)
        mode = "CRITICAL" if b < 10 and not charging else ("SAVER" if b < 30 else "NORMAL")
        return {"power_source": "SOLAR", "battery_percentage": b, "battery_voltage": round(3.3 + 0.9 * b / 100, 2),
                "solar_voltage": solar, "charging": charging, "power_mode": mode}

    def set_fill(self, percent: float):
        self.fill_percent = max(0.0, min(100.0, percent))

    def empty(self, residual: float | None = None):
        self.fill_percent = residual if residual is not None else random.uniform(0, 3)
        self.temperature_c = 24.0

    def distance_cm(self) -> float:
        d = self.cfg.height_cm * (1 - self.fill_percent / 100.0) + random.gauss(0, self.noise_cm)
        return round(max(2.0, d), 1)

    def weight_kg(self) -> float:
        w = self.cfg.max_weight_kg * DENSITY.get(self.cfg.waste_type, 0.4) * self.fill_percent / 100.0
        return round(max(0.0, w + random.gauss(0, 0.05)), 2)

    # ---- payloads (same structure as the firmware)
    def _base(self):
        return {"device_id": self.cfg.device_id, "bin_id": self.cfg.bin_id, "zone_id": self.cfg.zone_id}

    def _stamp(self, payload, timestamp=None):
        self.seq += 1
        payload["message_id"] = f"{self.cfg.device_id}-sim{self.boot}-{self.seq}"
        payload["timestamp"] = (timestamp or datetime.now(timezone.utc)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        return payload

    def telemetry(self, timestamp=None, **overrides) -> dict:
        distance = self.distance_cm()
        fill_local = max(0.0, min(100.0, (self.cfg.height_cm - max(distance, 2.0)) / self.cfg.height_cm * 100))
        payload = {
            **self._base(), "waste_type": self.cfg.waste_type, "mode": "SIMULATED",
            "distance_cm": distance, "fill_level": round(fill_local, 1), "weight_kg": self.weight_kg(),
            "device_status": "ONLINE", "rssi": random.randint(-75, -50), "firmware_version": "sim-1.0.0",
            **self.power_info(timestamp),
        }
        if self.cfg.waste_type == "PERISHABLE":
            payload["temperature_c"] = round(self.temperature_c + random.gauss(0, 0.3), 1)
        payload.update(overrides)
        return self._stamp(payload, timestamp)

    def invalid_telemetry(self, kind: str) -> dict:
        """Deliberately wrong readings for test scenario 6."""
        variants = {
            "negative_distance": {"distance_cm": -12.0, "fill_level": None},
            "distance_out_of_range": {"distance_cm": self.cfg.height_cm * 5, "fill_level": None},
            "overweight": {"weight_kg": self.cfg.max_weight_kg * 3},
            "negative_weight": {"weight_kg": -25.0},
            "sensor_error": {"device_status": "SENSOR_ERROR", "distance_cm": None, "weight_kg": None, "fill_level": None},
        }
        payload = self.telemetry(**variants[kind])
        return {k: v for k, v in payload.items() if v is not None}

    def status(self, device_status="ONLINE") -> dict:
        return self._stamp({**self._base(), "device_status": device_status, "firmware_version": "sim-1.0.0",
                            "uptime_s": self.seq * 30, "mode": "SIMULATED", **self.power_info()})

    def last_will(self) -> dict:
        return {"device_id": self.cfg.device_id, "device_status": "OFFLINE", "reason": "LWT"}

    def alert(self, alert="ULTRASONIC_ERROR", detail="No valid echo for 3 consecutive readings") -> dict:
        return self._stamp({**self._base(), "alert": alert, "detail": detail})
