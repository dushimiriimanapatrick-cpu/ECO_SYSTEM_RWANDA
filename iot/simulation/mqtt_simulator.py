#!/usr/bin/env python
"""ECOSMART RWANDA IoT simulator (clearly SIMULATED data, same payloads as the ESP32 firmware).

Examples
--------
  # all seeded devices: 0 % -> 10 % -> 20 % ... -> 100 %, a reading every 5 s over MQTT (local broker).
  # A bin stays full until a collector confirms the collection, then starts again from 0 %.
  python mqtt_simulator.py continuous

  # realistic random filling instead of 10 % steps
  python mqtt_simulator.py continuous --random

  # only one device, over HTTP instead of MQTT
  python mqtt_simulator.py --transport http continuous --device ESP32-001

  # one reading: bin 85 % full
  python mqtt_simulator.py send --device ESP32-001 --fill 85

  # a named scenario (empty | partial | almost_full | full | disconnect | invalid | collected)
  python mqtt_simulator.py scenario full --device ESP32-001

Devices and HTTP keys come from devices.local.json (written by `manage.py seed_demo`).
"""
from __future__ import annotations

import argparse
import os
import random
import signal
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from simulated_sensor import SimulatedBin, load_devices  # noqa: E402
from transports import HttpTransport, MqttTransport  # noqa: E402

HERE = Path(__file__).resolve().parent
SCENARIO_FILL = {"empty": 0, "partial": 50, "almost_full": 85, "full": 97}


def build_transport(args):
    if args.transport == "http":
        return HttpTransport(args.base_url)
    return MqttTransport(args.host, args.port, args.prefix, args.username, args.password, args.tls, args.ca_certs)


def pick(devices, wanted):
    if not wanted:
        return devices
    chosen = [d for d in devices if d.device_id in wanted]
    missing = set(wanted) - {d.device_id for d in chosen}
    if missing:
        raise SystemExit(f"Unknown device(s): {', '.join(sorted(missing))}")
    return chosen


def show(cfg, kind, payload, result):
    keys = ("fill_level", "distance_cm", "weight_kg", "temperature_c", "device_status", "alert")
    summary = " ".join(f"{k}={payload[k]}" for k in keys if k in payload)
    print(f"{time.strftime('%H:%M:%S')} {cfg.device_id:<10} {kind:<9} {summary}  ->  {result}", flush=True)


def cmd_send(args, transport, devices):
    for cfg in pick(devices, args.device):
        sim = SimulatedBin(cfg, fill_percent=args.fill)
        transport.connect(cfg, will=sim.last_will())
        overrides = {}
        if args.weight is not None:
            overrides["weight_kg"] = args.weight
        payload = sim.telemetry(**overrides)
        show(cfg, "telemetry", payload, transport.send(cfg, "telemetry", payload))


def cmd_scenario(args, transport, devices):
    for cfg in pick(devices, args.device):
        sim = SimulatedBin(cfg, noise_cm=0.0)
        transport.connect(cfg, will=sim.last_will())
        name = args.name
        if name in SCENARIO_FILL:
            sim.set_fill(SCENARIO_FILL[name])
            payload = sim.telemetry(weight_kg=0.0) if name == "empty" else sim.telemetry()
            show(cfg, "telemetry", payload, transport.send(cfg, "telemetry", payload))
        elif name == "invalid":
            for kind in ("negative_distance", "distance_out_of_range", "overweight", "negative_weight", "sensor_error"):
                payload = sim.invalid_telemetry(kind)
                show(cfg, f"invalid:{kind}", payload, transport.send(cfg, "telemetry", payload))
        elif name == "disconnect":
            sim.set_fill(40)
            payload = sim.telemetry()
            show(cfg, "telemetry", payload, transport.send(cfg, "telemetry", payload))
            transport.send(cfg, "alerts", sim.alert("POWER_LOSS", "Simulated power cut"))
            transport.disconnect(cfg, graceful=False)
            print(f"{cfg.device_id}: stopped transmitting. The backend marks it OFFLINE after iot.offline_after_seconds.")
        elif name == "collected":
            sim.empty(residual=1.5)
            payload = sim.telemetry()
            show(cfg, "telemetry", payload, transport.send(cfg, "telemetry", payload))
        else:
            raise SystemExit(f"Unknown scenario {name}")


def cmd_continuous(args, transport, devices):
    sims = {}
    for cfg in pick(devices, args.device):
        # step mode: no ultrasonic noise, so the dashboard shows exactly 0 %, 10 %, 20 % ...
        sims[cfg.device_id] = SimulatedBin(cfg, fill_percent=random.uniform(0, 40) if args.random else 0.0,
                                           noise_cm=0.4 if args.random else 0.0)
        transport.connect(cfg, will=sims[cfg.device_id].last_will())
    full_since = {}
    stop = {"flag": False}
    signal.signal(signal.SIGINT, lambda *_: stop.update(flag=True))
    print(f"Simulating {len(sims)} device(s) via {args.transport}; Ctrl+C to stop.")
    last_status = 0.0

    def handle_commands():
        """Commands from the backend (MQTT only). BIN_EMPTIED: a collector/truck emptied the bin in the app."""
        queue = getattr(transport, "commands", [])
        while queue:
            device_id, command = queue.pop(0)  # atomic: commands arrive from the MQTT network thread
            print(f"{device_id}: received command {command}")
            s = sims.get(device_id)
            if s is None:
                continue
            if command.get("command") == "REPORT_NOW":
                transport.send(s.cfg, "telemetry", s.telemetry())
            elif command.get("command") == "BIN_EMPTIED":
                s.empty(residual=0.0)  # start filling again from ~0 %
                full_since.pop(device_id, None)
                payload = s.telemetry()
                show(s.cfg, "telemetry", payload, transport.send(s.cfg, "telemetry", payload))

    while not stop["flag"]:
        cycle_start = time.time()
        for sim in sims.values():
            handle_commands()  # before every reading, so an emptied bin is never reported full again
            cfg = sim.cfg
            rate = args.fill_rate * (0.4 if cfg.category == "MAIN" else 1.0)
            if args.random:
                sim.add_waste(random.uniform(0, rate * 2))
            elif sim.seq:  # steps: the first reading reports the starting level (0 %)
                sim.set_fill(min(100.0, round(sim.fill_percent + args.step, 1)))
            if sim.fill_percent >= 95:
                full_since.setdefault(cfg.device_id, time.time())
                if args.empty_after and time.time() - full_since[cfg.device_id] > args.empty_after:
                    print(f"{cfg.device_id}: simulating physical emptying after {args.empty_after}s at full")
                    sim.empty()
                    full_since.pop(cfg.device_id, None)
            payload = sim.telemetry()
            show(cfg, "telemetry", payload, transport.send(cfg, "telemetry", payload))
        if time.time() - last_status > args.heartbeat:
            for sim in sims.values():
                transport.send(sim.cfg, "status", sim.status())
            last_status = time.time()
        handle_commands()
        time.sleep(max(0.1, args.interval - (time.time() - cycle_start)))
    transport.close()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--devices", default=str(HERE / "devices.local.json"), help="Device list JSON")
    p.add_argument("--transport", choices=["mqtt", "http"], default="mqtt")
    p.add_argument("--host", default=os.environ.get("MQTT_HOST", "localhost"))
    p.add_argument("--port", type=int, default=int(os.environ.get("MQTT_PORT", "1883")))
    p.add_argument("--prefix", default=os.environ.get("MQTT_TOPIC_PREFIX", "ecosmart"))
    p.add_argument("--username", default=os.environ.get("MQTT_SIM_USERNAME"), help="Shared broker user (default: per-device = device id)")
    p.add_argument("--password", default=os.environ.get("MQTT_SIM_PASSWORD"))
    p.add_argument("--tls", action="store_true")
    p.add_argument("--ca-certs")
    p.add_argument("--base-url", default=os.environ.get("ECOSMART_URL", "http://127.0.0.1:8000"))
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("send", help="Send one reading")
    s.add_argument("--device", action="append", required=True)
    s.add_argument("--fill", type=float, required=True)
    s.add_argument("--weight", type=float)

    sc = sub.add_parser("scenario", help="Run a named test scenario")
    sc.add_argument("name", choices=["empty", "partial", "almost_full", "full", "disconnect", "invalid", "collected"])
    sc.add_argument("--device", action="append", required=True)

    c = sub.add_parser("continuous", help="Continuous realistic simulation")
    c.add_argument("--device", action="append")
    c.add_argument("--interval", type=float, default=5.0, help="Seconds between readings (simulated sensors: 5 s; real nodes report hourly)")
    c.add_argument("--step", type=float, default=10.0, help="Fill %% added per reading: 0, 10, 20 ... 100")
    c.add_argument("--random", action="store_true", help="Random realistic filling instead of fixed steps")
    c.add_argument("--heartbeat", type=float, default=60.0)
    c.add_argument("--fill-rate", type=float, default=3.0, help="Average %% added per cycle")
    c.add_argument("--empty-after", type=float, default=0.0,
                   help="Seconds at full before the bin empties by itself (0 = only when a collector confirms the collection)")

    args = p.parse_args()
    devices = load_devices(args.devices)
    transport = build_transport(args)
    try:
        {"send": cmd_send, "scenario": cmd_scenario, "continuous": cmd_continuous}[args.command](args, transport, devices)
    finally:
        if args.command != "scenario":
            transport.close()
        else:
            time.sleep(1)


if __name__ == "__main__":
    main()
