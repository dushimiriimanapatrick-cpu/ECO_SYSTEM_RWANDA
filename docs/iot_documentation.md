# IoT Documentation – ECOSMART RWANDA

## 1. Hardware (per bin node)

| Component | Purpose | Notes |
|---|---|---|
| ESP32 DevKit (ESP32-WROOM-32) | MCU, Wi-Fi, MQTT | 3.3 V logic |
| Load cell (bar, 50–200 kg depending on bin) + **HX711** | Weight in kg | Mount under the bin platform; shield the cable |
| **HC-SR04** ultrasonic sensor | Distance to waste surface → fill % | Mount in the lid, pointing down; 2–400 cm range |
| DHT22 (optional, perishable bins) | Temperature inside the bin | Informational monitoring only. It does not measure freshness or safety |
| 3 LEDs (green/yellow/red) + 220 Ω | Traffic light: local fill indication | |
| Push button | Short press: report now. 3 s hold: tare | |
| Power | 5 V USB adapter, or Li-ion 18650 + charger + 5 V boost | Battery voltage on GPIO35 through a 2:1 divider |
| Voltage divider for ECHO (e.g. 1 kΩ / 2 kΩ) | HC-SR04 ECHO is 5 V; the ESP32 accepts 3.3 V | **Required on real hardware** |

### Wiring (matches `config.h` and the Wokwi diagrams)

| Signal | ESP32 pin | Device pin |
|---|---|---|
| Ultrasonic TRIG | GPIO 5 | HC-SR04 TRIG |
| Ultrasonic ECHO | GPIO 18 (via divider) | HC-SR04 ECHO |
| HX711 DOUT | GPIO 16 | HX711 DT |
| HX711 SCK | GPIO 4 | HX711 SCK |
| Simulated weight (simulation mode) | GPIO 34 (ADC1) | Potentiometer wiper |
| DHT22 data | GPIO 15 (10 kΩ pull-up) | DHT22 SDA |
| Battery sense | GPIO 35 (ADC1) | Divider midpoint |
| LEDs green / yellow / red | GPIO 25 / 26 / 27 | via 220 Ω |
| Button | GPIO 13 (INPUT_PULLUP) | to GND |
| HC-SR04 VCC / HX711 VCC | 5 V / 3.3 V | |
| Solar panel + (through 30 kΩ/10 kΩ divider, 4:1) | GPIO 32 (ADC1) | panel voltage |
| Charger CHRG (open drain) | GPIO 33 (INPUT_PULLUP) | LOW while charging |
| Battery + (through 2:1 divider) | GPIO 35 (ADC1) | battery voltage |

### LED traffic light

Exactly one LED is on, from the fill level: **green** below `LED_YELLOW_PERCENT` (80 %), **yellow** from 80 % up to
`LED_RED_PERCENT` (95 %), **red** from 95 % or on a sensor fault. The defaults in `config.h` match the platform settings
`iot.led.yellow_percent` / `iot.led.red_percent`. An administrator changes them in the dashboard (*IoT monitoring →
LED thresholds*): the settings are saved and sent to every node with the MQTT command
`SET_LED_THRESHOLDS {"yellow_percent": 70, "red_percent": 90}`; the node stores them in flash. The dashboard tiles show
the same colour for every sensor (virtual sensors included) and **off** when a device is offline. The four Wokwi circuits
have the same three LEDs on GPIO 25 / 26 / 27.

### Solar power (keeps the node running without mains)

Kit per node: **6 V / 2–3 W solar panel → CN3791 (MPPT) or TP4056 charger → 18650 Li-ion 3000 mAh → 3.3 V
LDO/buck → ESP32**. The battery powers the node at night and is recharged during the day. Configure it in `config.h`
(`POWER_SOURCE "SOLAR"`, pins, thresholds). The firmware manages power by itself:

| Battery | Mode | Behaviour |
|---|---|---|
| ≥ 30 % | `NORMAL` | report every `REPORT_INTERVAL_S` (30 s), LEDs on |
| < 30 % | `SAVER` | report every 5 min, full-bin check every 60 s, LEDs off |
| < 10 % and not charging | `CRITICAL` | send a last report, then deep sleep 30 min, wake, report, repeat until the sun recharges it |

Every telemetry/status message carries `power_source`, `battery_percentage`, `battery_voltage`, `solar_voltage`,
`charging` and `power_mode`. The backend stores them on the device (IoT monitoring shows a sun icon with panel volts,
a charging bolt and the power mode). A low battery on a solar node that is not charging raises an alert that suggests
cleaning or un-shading the panel, and `CRITICAL` raises a power alert. If a node still goes silent, the heartbeat
check marks it OFFLINE as usual. In Wokwi, the **sun** knob is the panel (≈45 % = 6 V full sun) and the **battery**
knob the battery (50 % = empty … 64 % = full).

## 2. Firmware – `iot/firmware/ecosmart_bin_node/`

| File | Content |
|---|---|
| `ecosmart_bin_node.ino` | Firmware: sensors, median filter, Wi-Fi/MQTT reconnect with back-off, ring buffer, NTP time, commands, LEDs |
| `config.h` | Device ID, bin, zone, waste type, sensor mode, geometry, thresholds, intervals, pins |
| `secrets.example.h` | Copy to `secrets.h` (git-ignored): Wi-Fi, broker host, per-device MQTT credentials, CA certificate |

**Libraries:** MQTT (Joel Gaehwiler / 256dpi), ArduinoJson 7, HX711 Arduino Library (Bogdan Necula), DHT sensor library +
Adafruit Unified Sensor. **Board:** "ESP32 Dev Module" (esp32 by Espressif).

### Two weight modes, one payload
* `USE_HX711 1`, **physical mode.** Reads the load cell through the HX711 (`get_units(5)`) with a stored calibration factor and tare offset.
* `USE_HX711 0`, **simulation mode.** A potentiometer on GPIO34 is mapped to 0–120 % of `BIN_MAX_WEIGHT_KG` (above 100 % tests overload flagging).

Both send `"mode": "PHYSICAL" | "SIMULATED"` and the same JSON fields.

### Calibration (physical mode)
1. Empty bin on the scale: send `TARE` (dashboard *IoT devices → Send command*, or hold the button 3 s).
2. Place a known weight (e.g. 10 kg): send `CALIBRATE` with `{"known_weight_kg": 10}`.
3. The factor and offset are stored in flash (`Preferences`) and survive reboots.
4. Set `BIN_HEIGHT_CM` to the measured distance from the sensor face to the empty bin floor.

### Behaviour
* Telemetry every `REPORT_INTERVAL_S` (default 30 s, remote `SET_INTERVAL`), plus an immediate report when the bin crosses the full threshold.
* Heartbeat (`…/status`) every 60 s with uptime, heap, RSSI, reconnect counters, buffered count and firmware version.
* Ultrasonic: 5 pulses, median, at least 3 valid echoes, else no distance. After 3 failures it publishes the alert `ULTRASONIC_ERROR`. Same for HX711.
* **Offline buffer:** up to 20 readings in RAM with their `message_id` and NTP timestamp, flushed on reconnect.
* **Last will:** `{"device_status":"OFFLINE","reason":"LWT"}` on `…/status`. The backend logs it, and the heartbeat threshold decides OFFLINE.
* `message_id` = `<device>-<boot counter>-<sequence>`, so the backend drops duplicates.

## 3. MQTT

| Topic | Direction | QoS |
|---|---|---|
| `ecosmart/zones/{zone_code}/bins/{bin_code}/telemetry` | device → backend | 1 |
| `ecosmart/zones/{zone_code}/bins/{bin_code}/status` | device → backend (heartbeat, LWT) | 1 |
| `ecosmart/zones/{zone_code}/bins/{bin_code}/alerts` | device → backend | 1 |
| `ecosmart/devices/{device_id}/commands` | backend → device | 1 |

**Security:** `allow_anonymous false`, a password file, and an ACL generated from the registry
(`python manage.py generate_mosquitto_acl --output iot/mqtt/config/acl`). Each device may only publish to its
own bin topics and read its own commands. TLS listener on 8883 ([iot/mqtt/config/mosquitto.conf](../iot/mqtt/config/mosquitto.conf)).
The backend additionally checks that topic, payload `device_id`, `bin_id`, `zone_id` and `waste_type` match the registry.

## 4. Backend validation of each reading

| Check | Result |
|---|---|
| Unknown or inactive device, no bin, or device/bin/zone/topic mismatch | REJECTED + `AUTH_FAILURE` event |
| Duplicate `message_id` (or same timestamp without id) | ignored (counted as heartbeat) |
| No measurement / `device_status=SENSOR_ERROR` | REJECTED |
| distance < 0 or > 150 % of bin height | REJECTED |
| fill outside 0–100 (when no distance) | REJECTED |
| weight < −0.5 kg | REJECTED. −0.5…0 is clamped to 0 (tare noise) |
| weight > 110 % of max weight | FLAGGED (stored, not applied, staff alerted) |
| timestamp > 5 min in the future | FLAGGED |
| timestamp older than the latest applied reading | OUT_OF_ORDER (stored only) |
| temperature outside −20…90 °C | temperature ignored, issue recorded |

Fill level is **recomputed on the server** from `distance_cm` and the registered bin height. The device value is informational.
All limits are editable in *System settings*.

## 5. Wokwi simulation – `iot/simulation/wokwi/`

Four generated projects, one per configuration: `household_perishable`, `household_non_perishable`, `main_perishable`,
`main_non_perishable`. Each has `sketch.ino`, `config.h`, `secrets.h`, `diagram.json`, `libraries.txt`, `wokwi.toml`.

Generate them (IDs are taken from `iot/simulation/devices.local.json` after `seed_demo`):

```bash
python iot/simulation/wokwi/build_wokwi_projects.py --broker broker.hivemq.com --prefix ecosmart-demo-<random>
```

**Online simulator (wokwi.com):**
1. Create a new *ESP32* project, then replace `sketch.ino` and `diagram.json` with the generated files.
2. Add `config.h`, `secrets.h` and `libraries.txt` as new files (same content).
3. Start the simulation. Click the HC-SR04 to set the distance (fill level) and move the slide potentiometer to set the weight.
4. Run the backend listener against the same public broker and prefix:
   `MQTT_HOST=broker.hivemq.com MQTT_TOPIC_PREFIX=ecosmart-demo-<random> python manage.py run_mqtt_listener`

**Limitations and alternatives (honest notes):**
* The online simulator cannot reach `localhost`, so a **public broker** is needed. Use a unique prefix and only fictional data.
  Alternative: *Wokwi for VS Code* with the private IoT gateway (reaches your local broker), or the Python simulator.
* **No load-cell model:** weight is simulated with a potentiometer (simulation mode). The HX711 code path is used on real hardware only.
* MQTT TLS is not used in the public-broker setup.

## 6. Python simulator – `iot/simulation/`

| File | Purpose |
|---|---|
| `simulated_sensor.py` | Physical model of a bin (fill, density-based weight, temperature, battery). Same payload as the firmware |
| `transports.py` | MQTT (one client per device, last will, command subscription) and HTTP (device key) transports |
| `mqtt_simulator.py` | CLI: `continuous`, `send`, `scenario` |
| `run_scenarios.py` | Runs test scenarios 1–7 against a running backend and verifies results through the API |

```bash
python iot/simulation/mqtt_simulator.py continuous --interval 5 --fill-rate 4      # all seeded devices
python iot/simulation/mqtt_simulator.py send --device ESP32-001 --fill 97
python iot/simulation/mqtt_simulator.py scenario invalid --device ESP32-001
python iot/simulation/mqtt_simulator.py --transport http continuous --device ESP32-002
python iot/simulation/run_scenarios.py --transport mqtt
```

### Dashboard sensor simulator (no hardware, no scripts)

Web dashboard → **Overview → Sensor simulator** (admins, platform staff, zone managers for their zones;
API `POST /api/iot/simulate/`). Readings go through the same `ingest_telemetry` pipeline as MQTT/HTTP (source
*Manual / simulator*), so bin status, automatic collection requests, notifications, IoT monitoring, charts, analytics
and reports all update.

* **Single reading:** pick a bin, set fill level (shown as ultrasonic distance), weight (auto or manual), temperature,
  battery, solar voltage (auto from time of day), charging, sensor error. Presets: empty, half, almost full, full,
  overweight, hot, sensor error, night/low battery, sunny/charging.
* **History:** N readings over the last H hours (fill rising from → to, solar by day, battery drain at night).
* **Whole zone:** one random reading for every simulated bin of a zone.
* **Offline:** make a device stop reporting; the heartbeat check marks it and its bin OFFLINE.

Physical devices can only be simulated by administrators. Turn the feature off in production with the system setting
`iot.simulator_enabled = false`.

### Automatic virtual sensors for new bins

Every bin created through the platform (household approval, *Households → New*, *Provision bins*, *Household bins → New*,
bin replacement) gets a virtual sensor `VS-<bin code>` (mode SIMULATED, ultrasonic + simulated weight, + temperature for
perishable bins) while system setting `iot.auto_virtual_sensors` is on. Both simulators can use it immediately. Registering a
physical device (or an administrator's simulated / Wokwi device) for the bin detaches and deactivates the virtual sensor; its
readings stay in the history. Existing bins without a device: `python manage.py ensure_virtual_sensors` (`--dry-run` to list).

### Scenario control center (virtual sensor testing)

The default tab of the Sensor simulator page. It tests how the notification system reacts when a sensor is right or wrong.
For every **virtual sensor** (an active IoT device in *Simulation* mode attached to an active bin) the tester sets two
**independent** values: the *actual* bin condition (Empty 0 %, Partially filled 1–79 %, Nearly full 80–99 %, Full 100 %)
and the *sensor reading* (FULL / NOT FULL). Changing one never changes the other.

| Actual bin | Sensor reading | Result | Notification |
|---|---|---|---|
| FULL | FULL | FULL BIN DETECTED | `[Simulation] Full bin detected` to admins/staff, zone managers and the zone's collectors |
| FULL | NOT FULL | MISSED DETECTION | none: shown on the dashboard as a sensor detection error |
| NOT FULL | FULL | FALSE POSITIVE | `[Simulation] Sensor false positive` to admins/staff and zone managers |
| NOT FULL | NOT FULL | NORMAL OPERATION | none |

* **Scope:** *Simulate All Zones* (every virtual sensor of your zones) or *Select Zones* → tick sensors → *Simulate Selected Zones*.
  *Reset Simulation* sets sensors back to untested (history is kept).
* **Live platform feed** (switch *Send sensor data to the live platform*, on by default; API `apply_to_platform`): every
  virtual sensor also sends a normal telemetry reading (source *Manual / simulator*, firmware `virtual-sensor-simulator`)
  through `ingest_telemetry`. The platform only knows what the **sensor** says: FULL → 100 %; NOT FULL → the actual level,
  capped just below the `bin.threshold.full` threshold. So a false positive raises a needless collection request and a missed
  detection leaves a full bin unnoticed, exactly as in reality. Devices show ONLINE in IoT monitoring; bin levels/status, the map,
  charts, analytics and automatic collection requests follow the data. With the switch off the run is a sandbox (history only).
* **Continuous simulation** runs **on the server** (`SimulationSession` + a background thread): report every 5/10/30/60 s for
  5 min … 2 h or until stopped, optionally raising the actual level each cycle. It keeps running when the simulator page is
  closed; IoT monitoring shows a banner and refreshes every 5 s while it runs. One session at a time; if the server stops, the
  session is marked *Interrupted*. Physical devices are listed but always excluded.
* **Storage:** `SimulationRun` / `SimulationResult` (incl. reported level, reading, bin status after, collection request) and
  `VirtualSensorState` (saved configuration). The dev SQLite database uses WAL mode so the background simulation does not block
  other requests.
* **Deduplication:** alerts use the normal notification service with a dedupe key per sensor and *condition episode*. Repeating
  a run with an unchanged condition stores a new result with *Duplicate suppressed*. When the condition changes and comes back,
  it is notified again.
* **API:** `GET /api/iot/simulation/sensors/`, `POST /api/iot/simulation/run/`, `POST /api/iot/simulation/reset/`,
  `GET /api/iot/simulation/session/`, `POST /api/iot/simulation/session/start/`, `POST /api/iot/simulation/session/stop/`,
  `GET /api/iot/simulation/runs/[{id}/]`, `GET /api/iot/simulation/results/` (filters `date_from`, `date_to`, `zone`, `device`,
  `bin`, `outcome`, `notification_status`, `scope`, `run`). Tests: `apps/iot/tests_simulation.py`.

## 7. Test scenarios (prompt §23)

| # | Scenario | Expected | Verified result (2026-11-18, MQTT and HTTP) |
|---|---|---|---|
| 1 | Empty bin | 0 kg, 0 %, EMPTY/NORMAL | PASS – fill 0.00, EMPTY |
| 2 | Partially filled | weight ↑, 50 %, FILLING | PASS – fill 50.00, 11.01 kg, FILLING |
| 3 | Almost full | 85 %, ALMOST_FULL | PASS – fill 85.00, ALMOST_FULL |
| 4 | Full | ≥ 95 %, FULL, request generated | PASS – 4 full readings → exactly 1 request, collector auto-assigned |
| 5 | Sensor disconnected | eventually OFFLINE, alert | PASS – not offline right away, OFFLINE after threshold, event + notification. Recovers on next message |
| 6 | Invalid readings | rejected or flagged, no request | PASS – 5/5 rejected/flagged, bin unchanged, no request |
| 7 | Collection completed | record created, fresh reading sets status | PASS – COLLECTED after confirmation, COMPLETED after transfer + fresh empty reading. Main-bin truck cycle ran when the main bin was full |
