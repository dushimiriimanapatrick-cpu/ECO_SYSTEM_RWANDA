#!/usr/bin/env python
"""Run IoT test scenarios 1-7 (prompt §23) against a RUNNING backend and verify the outcome via the API.

    # backend + (for MQTT) broker and `manage.py run_mqtt_listener` must be running
    python run_scenarios.py --transport mqtt
    python run_scenarios.py --transport http

Uses the demo accounts created by `manage.py seed_demo` (superadmin / admin / collectors).
It temporarily lowers `iot.offline_after_seconds` to make scenario 5 fast and restores it afterwards.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from simulated_sensor import SimulatedBin, load_devices  # noqa: E402
from transports import HttpTransport, MqttTransport  # noqa: E402

HERE = Path(__file__).resolve().parent


class Api:
    def __init__(self, base, username, password):
        self.base = base.rstrip("/")
        self.token = self.call("POST", "/api/auth/login/", {"username": username, "password": password}, auth=False)["access"]

    def call(self, method, path, body=None, auth=True, params=None):
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{method} {path} -> {e.code}: {e.read()[:300]!r}") from None


class Runner:
    def __init__(self, args):
        self.args = args
        devices = load_devices(args.devices)
        household = [d for d in devices if d.category == "HOUSEHOLD" and d.waste_type == "PERISHABLE"]
        self.cfg = next((d for d in household if d.device_id == args.device), household[0] if household else None)
        if self.cfg is None:
            raise SystemExit("No household perishable device in devices file")
        self.sim = SimulatedBin(self.cfg, noise_cm=0.0)  # deterministic readings for exact expected values
        self.transport = HttpTransport(args.base_url) if args.transport == "http" else MqttTransport(args.host, args.port, args.prefix)
        self.transport.connect(self.cfg, will=self.sim.last_will())
        self.admin = Api(args.base_url, args.admin, args.password)
        self.superadmin = Api(args.base_url, args.superadmin, args.password)
        dev = self.admin.call("GET", "/api/iot/devices/", params={"search": self.cfg.device_id})["results"][0]
        self.device_pk, self.bin_pk = dev["id"], dev["bin"]
        self.results = []

    # ---- helpers
    def send(self, payload, kind="telemetry"):
        return self.transport.send(self.cfg, kind, payload)

    def bin(self):
        return self.admin.call("GET", f"/api/bins/{self.bin_pk}/")

    def wait_for(self, predicate, timeout=None):
        deadline = time.time() + (timeout or self.args.timeout)
        last = None
        while time.time() < deadline:
            last = predicate()
            if last:
                return last
            time.sleep(0.5)
        return last

    def open_requests(self):
        return self.admin.call("GET", "/api/collections/requests/", params={"bin": self.bin_pk, "open": "true"})["results"]

    def check(self, name, ok, detail):
        self.results.append((name, bool(ok), detail))
        print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")

    def reading(self, fill, weight=None):
        self.sim.set_fill(fill)
        return self.send(self.sim.telemetry(**({"weight_kg": weight} if weight is not None else {})))

    # ---- scenarios
    def prepare(self):
        for r in self.open_requests():
            self.admin.call("POST", f"/api/collections/requests/{r['id']}/cancel/", {"reason": "Scenario test reset"})
        setting = next(s for s in self.superadmin.call("GET", "/api/settings/") if s["key"] == "iot.offline_after_seconds")
        self.offline_setting = (setting["id"], setting["value"])
        self.superadmin.call("PATCH", f"/api/settings/{setting['id']}/", {"value": str(self.args.offline_after)})

    def restore(self):
        if hasattr(self, "offline_setting"):
            self.superadmin.call("PATCH", f"/api/settings/{self.offline_setting[0]}/", {"value": self.offline_setting[1]})

    def t1_empty(self):
        self.reading(0, 0.0)
        b = self.wait_for(lambda: (lambda b: b if float(b["fill_level_percent"]) <= 3 else None)(self.bin()))
        self.check("TEST 1 empty bin", b and b["status"] in ("EMPTY", "NORMAL"), f"fill={b and b['fill_level_percent']} status={b and b['status']}")

    def t2_partial(self):
        self.reading(50)
        b = self.wait_for(lambda: (lambda b: b if 45 <= float(b["fill_level_percent"]) <= 55 else None)(self.bin()))
        self.check("TEST 2 partially filled", b and b["status"] == "FILLING" and float(b["current_weight_kg"]) > 0,
                   f"fill={b and b['fill_level_percent']} weight={b and b['current_weight_kg']} status={b and b['status']}")

    def t6_invalid(self):
        before = self.bin()
        for kind in ("negative_distance", "distance_out_of_range", "overweight", "negative_weight", "sensor_error"):
            self.send(self.sim.invalid_telemetry(kind))
        time.sleep(2)
        readings = self.admin.call("GET", f"/api/bins/{self.bin_pk}/readings/", params={"page_size": 5})["results"]
        bad = [r for r in readings if r["disposition"] in ("REJECTED", "FLAGGED")]
        after = self.bin()
        self.check("TEST 6 invalid readings", len(bad) == 5 and after["fill_level_percent"] == before["fill_level_percent"] and not self.open_requests(),
                   f"{len(bad)}/5 rejected-or-flagged, fill unchanged={after['fill_level_percent'] == before['fill_level_percent']}, no request={not self.open_requests()}")

    def t3_almost_full(self):
        self.reading(85)
        b = self.wait_for(lambda: (lambda b: b if b["status"] == "ALMOST_FULL" else None)(self.bin()))
        self.check("TEST 3 almost full", b and b["status"] == "ALMOST_FULL", f"fill={b and b['fill_level_percent']} status={b and b['status']}")

    def t4_full(self):
        for _ in range(4):  # repeated full readings must not create more requests
            self.reading(98)
            time.sleep(0.4)
        reqs = self.wait_for(self.open_requests)
        time.sleep(1.5)
        reqs = self.open_requests()
        b = self.bin()
        self.request = reqs[0] if reqs else None
        self.check("TEST 4 full -> one collection request", len(reqs) == 1 and b["status"] in ("COLLECTION_REQUESTED", "COLLECTION_ASSIGNED"),
                   f"open requests={len(reqs)} ({reqs[0]['code'] if reqs else '-'}) bin status={b['status']} collector={reqs[0]['collector_name'] if reqs else '-'}")

    def t7_collected(self):
        req = self.request
        if not req or not req["assigned_collector"]:
            self.check("TEST 7 collection completed", False, "no assigned request (assign a collector to the zone)")
            return
        username = self.admin.call("GET", f"/api/users/{req['assigned_collector']}/")["username"]
        collector = Api(self.args.base_url, username, self.args.password)
        collector.call("POST", f"/api/collections/requests/{req['id']}/accept/")
        collector.call("POST", f"/api/collections/requests/{req['id']}/collect/", {"client_event_id": f"scenario-{req['id']}"})
        status_after_collect = self.bin()["status"]
        main = collector.call("GET", "/api/main-bins/", params={"zone": req["zone"], "waste_type": req["waste_type"]})["results"][0]
        self.ensure_main_bin_capacity(main, float(req["current_weight_kg"] or 0) + 5)
        collector.call("POST", "/api/transfers/", {"collection_request": req["id"], "destination_main_bin": main["id"]})
        self.sim.empty(residual=1)
        self.send(self.sim.telemetry())
        done = self.wait_for(lambda: (lambda r: r if r["status"] == "COMPLETED" else None)(self.admin.call("GET", f"/api/collections/requests/{req['id']}/")))
        b = self.bin()
        self.check("TEST 7 collection completed", status_after_collect == "COLLECTED" and done and b["status"] in ("EMPTY", "NORMAL"),
                   f"after confirm={status_after_collect}, request={done and done['status']}, fresh reading status={b['status']}, record={done and done['record'] and done['record']['weight_kg']} kg")

    def ensure_main_bin_capacity(self, main, incoming_kg):
        """If the main bin cannot take the transfer, run the full truck workflow (prompt §12) through the API."""
        projected = max(float(main["current_weight_kg"]), float(main["ledger_weight_kg"])) + incoming_kg
        if projected <= float(main["max_weight_kg"]) * 1.1:
            return
        print(f"      main bin {main['code']} is full ({projected:.1f} kg projected): running truck cycle")
        point = self.admin.call("GET", f"/api/collection-points/{main['collection_point']}/")
        manager = Api(self.args.base_url, self.admin.call("GET", f"/api/users/{point['manager']}/")["username"], self.args.password)
        mbrs = self.admin.call("GET", "/api/collections/main-bin-requests/", params={"main_bin": main["id"], "open": "true"})["results"]
        mbr = mbrs[0] if mbrs else manager.call("POST", f"/api/main-bins/{main['id']}/request-truck/", {"notes": "scenario test"})
        if mbr["status"] == "PENDING":
            mbr = manager.call("POST", f"/api/collections/main-bin-requests/{mbr['id']}/request-truck/")
        vehicle = next(v for v in self.admin.call("GET", "/api/vehicles/")["results"] if v["current_driver"] and v["status"] in ("AVAILABLE", "ASSIGNED"))
        driver_user = self.admin.call("GET", f"/api/users/{vehicle['current_driver']['id']}/")["username"]
        if mbr["status"] == "TRUCK_REQUESTED":
            mbr = self.admin.call("POST", f"/api/collections/main-bin-requests/{mbr['id']}/assign/", {"vehicle": vehicle["id"], "driver": vehicle["current_driver"]["id"]})
        driver = Api(self.args.base_url, driver_user, self.args.password)
        for step in ("accept", "depart"):
            mbr = driver.call("POST", f"/api/collections/main-bin-requests/{mbr['id']}/{step}/")
        mbr = driver.call("POST", f"/api/collections/main-bin-requests/{mbr['id']}/pickup/", {"pickup_weight_kg": f"{max(float(main['current_weight_kg']), float(main['ledger_weight_kg'])):.2f}"})
        facility = next(f for f in self.admin.call("GET", "/api/facilities/")["results"]
                        if f["accepts_perishable" if main["waste_type"] == "PERISHABLE" else "accepts_non_perishable"])
        mbr = driver.call("POST", f"/api/collections/main-bin-requests/{mbr['id']}/deliver/", {"destination": facility["id"]})
        # the main bin's own sensor now reports it empty
        main_cfg = next(d for d in load_devices(self.args.devices) if d.bin_id == main["code"])
        main_sim = SimulatedBin(main_cfg)
        self.transport.connect(main_cfg, will=main_sim.last_will())
        main_sim.empty(residual=0)
        self.transport.send(main_cfg, "telemetry", main_sim.telemetry(weight_kg=0.0))
        refreshed = self.wait_for(lambda: (lambda b: b if float(b["current_weight_kg"]) < 5 else None)(self.admin.call("GET", f"/api/main-bins/{main['id']}/")))
        self.check("MAIN BIN truck cycle", mbr["status"] == "COMPLETED" and refreshed,
                   f"{mbr['code']} {mbr['status']} via {mbr['vehicle_registration']} -> {mbr['destination_name']}, {mbr['pickup_weight_kg']} kg; main bin now {refreshed and refreshed['status']}")

    def t5_disconnect(self):
        self.reading(30)
        self.wait_for(lambda: self.admin.call("GET", f"/api/iot/devices/{self.device_pk}/")["connection_status"] == "ONLINE")
        self.transport.disconnect(self.cfg, graceful=False)
        early = self.admin.call("POST", "/api/iot/devices/check-heartbeats/")["marked_offline"]
        print(f"      waiting {self.args.offline_after + 2}s for the heartbeat threshold…")
        time.sleep(self.args.offline_after + 2)
        late = self.admin.call("POST", "/api/iot/devices/check-heartbeats/")["marked_offline"]
        dev = self.admin.call("GET", f"/api/iot/devices/{self.device_pk}/")
        events = self.admin.call("GET", f"/api/iot/devices/{self.device_pk}/events/")["results"]
        self.check("TEST 5 sensor disconnected", self.cfg.device_id not in early and dev["connection_status"] == "OFFLINE"
                   and any(e["event_type"] == "OFFLINE" for e in events),
                   f"not offline immediately={self.cfg.device_id not in early}, after threshold={dev['connection_status']}, offline event={'yes' if any(e['event_type'] == 'OFFLINE' for e in events) else 'no'} ({late})")
        self.transport.connect(self.cfg, will=self.sim.last_will())
        self.reading(5)
        dev = self.wait_for(lambda: (lambda d: d if d["connection_status"] == "ONLINE" else None)(self.admin.call("GET", f"/api/iot/devices/{self.device_pk}/")))
        self.check("TEST 5b device recovers", bool(dev), f"connection={dev and dev['connection_status']}")

    def run(self):
        print(f"Device {self.cfg.device_id} -> bin {self.cfg.bin_id} via {self.args.transport}\n")
        try:
            self.prepare()
            for step in (self.t1_empty, self.t2_partial, self.t6_invalid, self.t3_almost_full, self.t4_full, self.t7_collected, self.t5_disconnect):
                try:
                    step()
                except Exception as exc:  # report and continue with the next scenario
                    self.check(step.__name__, False, f"error: {exc}")
        finally:
            self.restore()
            self.transport.close()
        passed = sum(ok for _, ok, _ in self.results)
        print(f"\n{passed}/{len(self.results)} checks passed")
        return passed == len(self.results)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--devices", default=str(HERE / "devices.local.json"))
    p.add_argument("--device", help="Household perishable device id (default: first one)")
    p.add_argument("--transport", choices=["mqtt", "http"], default="mqtt")
    p.add_argument("--host", default="localhost")
    p.add_argument("--port", type=int, default=1883)
    p.add_argument("--prefix", default="ecosmart")
    p.add_argument("--base-url", default="http://127.0.0.1:8000")
    p.add_argument("--admin", default="admin")
    p.add_argument("--superadmin", default="superadmin")
    p.add_argument("--password", default="EcoSmart#2026", help="Demo account password")
    p.add_argument("--offline-after", type=int, default=12, help="Temporary iot.offline_after_seconds for scenario 5")
    p.add_argument("--timeout", type=float, default=10)
    args = p.parse_args()
    sys.exit(0 if Runner(args).run() else 1)


if __name__ == "__main__":
    main()
