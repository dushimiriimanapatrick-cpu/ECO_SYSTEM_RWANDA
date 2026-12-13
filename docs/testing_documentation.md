# Testing Report – ECOSMART RWANDA

Date: 2026-11-18 · Environment: Windows 11, Python 3.13.7, Django 5.2.19, Flutter 3.41.6 / Dart 3.11.4, SQLite (dev),
amqtt 0.12 dev broker (Mosquitto not installed on the test machine), Chrome 157 (headless, Playwright).

## 1. Summary

| Suite | How to run | Result |
|---|---|---|
| Backend unit + service tests | `cd backend && python manage.py test apps` | **45 / 45 pass** |
| API, RBAC and end-to-end workflow (§31 steps 1–26) | included above (`apps/core/tests_api.py`) | pass |
| IoT scenarios 1–7 over **MQTT** (simulator → broker → listener → DB → API) | `python iot/simulation/run_scenarios.py --transport mqtt` | **8 / 8 checks pass** |
| IoT scenarios 1–7 over **HTTP** ingest | `… --transport http` | **8 / 8 checks pass** |
| Web dashboard in a real browser (6 roles, 25 pages, create via modal, 390 px layout) | Playwright script | **0 JS errors, 0 failed API calls**, no horizontal overflow |
| Flutter static analysis | `flutter analyze` | **No issues** |
| Flutter unit + widget tests | `flutter test` | **12 / 12 pass** |
| Android release build | `android/gradlew assembleRelease` (JDK 21) | **Built**: `app-release.apk` 72.5 MB |
| ESP32 firmware compilation | `arduino-cli compile --fqbn esp32:esp32:esp32` | **Compiles** in simulation and physical (HX711) mode, 74 % flash / 15 % RAM, no warnings |
| `manage.py check --deploy` (DEBUG=False) | | only the optional HSTS-preload notice (plus a test-only key warning) |

## 2. Backend tests (45)

| Area | Tests (file) | What is verified |
|---|---|---|
| Maths & thresholds | `iot/tests.py::MathTests` | fill formula + clamping, weight utilisation not clamped, status bands, configurable thresholds, topic parsing |
| Scenarios 1–7 | `iot/tests.py::IngestionScenarioTests` | empty, 50 % FILLING, 85 % ALMOST_FULL (one notification), FULL → exactly one auto-assigned request, offline only after threshold + recovery, 6 invalid payload types rejected/flagged without request, collection verified by a fresh reading |
| Device security | `iot/tests.py::IngestionSecurityTests` | unknown device, device claiming another bin/zone/category, topic ≠ registered bin, duplicate `message_id`, out-of-order readings, invalid JSON, same-second readings, MQTT last-will handling |
| Collection workflow | `collections/tests.py::HouseholdWorkflowTests` | only the assigned collector can act, no state skipping, offline idempotency, QR mismatch, category mismatch / overweight transfer rejected, cancel restores status, **no double counting** in reports |
| Main bins & trucks | `collections/tests.py::MainBinWorkflowTests` | full main bin → one truck request, no dispatch before the manager's request, full truck lifecycle, vehicle capacity, driver must be assigned to the vehicle |
| Auth | `core/tests_api.py::AuthApiTests` | register → login → profile → refresh rotation (old token rejected) → logout blacklist. Failed login audited. Anonymous access denied |
| RBAC | `core/tests_api.py::RbacTests` | household isolation (404 on other household's bins/readings), zone manager limited to zone, collector sees only own tasks and cannot cancel, admin cannot create admins, staff read-only, settings permissions + threshold ordering validation, scoped CSV/PDF reports |
| End-to-end | `core/tests_api.py::EndToEndWorkflowTests` | the 26 steps of prompt §31 using only public APIs (zone → household → 2 bins → devices → HTTP telemetry → request → collector → transfer → main bin full → truck → driver → delivery → reports) |
| Web pages | `dashboard/tests.py` | every page × every role returns 200 or 403 as configured. Object scoping on bin detail |

## 3. IoT scenario run (live, MQTT)

```
Device ESP32-001 -> bin BIN-000001 via mqtt
PASS  TEST 1 empty bin: fill=0.00 status=EMPTY
PASS  TEST 2 partially filled: fill=50.00 weight=11.01 status=FILLING
PASS  TEST 6 invalid readings: 5/5 rejected-or-flagged, fill unchanged=True, no request=True
PASS  TEST 3 almost full: fill=85.00 status=ALMOST_FULL
PASS  TEST 4 full -> one collection request: open requests=1 (CR-000073) bin status=COLLECTION_ASSIGNED collector=Claude Collector
PASS  TEST 7 collection completed: after confirm=COLLECTED, request=COMPLETED, fresh reading status=EMPTY, record=21.53 kg
PASS  TEST 5 sensor disconnected: not offline immediately=True, after threshold=OFFLINE, offline event=yes
PASS  TEST 5b device recovers: connection=ONLINE
8/8 checks passed
```

In an earlier run the main bin was already full. The runner then executed the full truck workflow through the API
(manager request → admin assignment → driver accept/depart/pickup/delivery → main-bin sensor reading) and logged
`PASS MAIN BIN truck cycle: MBR-000006 COMPLETED via RAD 501 A -> Kigali composting plant`.

## 4. Defects found by testing and fixed

| # | Found by | Defect | Fix |
|---|---|---|---|
| 1 | API tests | Failed logins were not audited (exception raised before audit) | Audit in an exception handler |
| 2 | API tests | Main bin creation required `zone` although it is derived from the collection point | Zone derived and validated in the serializer |
| 3 | Live MQTT run | Two readings in the same second were treated as out of order | Only strictly older readings are OUT_OF_ORDER (regression test added) |
| 4 | Live MQTT run | Runner tried to transfer into a full main bin. The system correctly refused | Runner performs the operational truck cycle first |
| 5 | Flutter tests | Auto-refresh loop kept running after a screen was closed | `Timer` cancelled in `dispose()` |
| 6 | Browser test | KPI values wrapped and showed unrounded kg after live refresh | Rounded values, compact tiles |
| 7 | Browser test | Category badge stretched in household bin cards | Flex alignment fix |
| 8 | Schema generation | Plain APIViews missing from Swagger. Scoping crashed for anonymous schema requests | `extend_schema` annotations. Anonymous user has empty scope |

## 5. Test data

`python manage.py seed_demo --history-days 10` creates fictional people (no real personal data) in real public
Rwandan locations, 2 zones, 12 households, 24 household bins, 4 main bins, 28 simulated devices, 2 trucks, 3 facilities.
Simulated history is produced by sending simulated telemetry through the real ingestion pipeline and running the
real collection services. Nothing is inserted directly into the result tables.

## 6. Builds and items not verifiable on this machine

| Item | Status |
|---|---|
| Android release APK | Built successfully (signed with the debug key; configure a release keystore before distribution). Flutter's default JDK on this machine is 25, which Gradle 8.14 cannot run. The build used a portable JDK 21 |
| ESP32 firmware compile | Compiled with arduino-esp32 3.3.13, MQTT 2.5.3, ArduinoJson 7.4.3, HX711 0.7.5, DHT 1.4.7 in both modes. Not flashed to a board |
| Physical hardware (HX711, HC-SR04 on a real bin) | **Not tested.** No hardware was available. Calibration procedure documented |
| Wokwi online run | **Not executed here.** Projects are generated and wiring matches the firmware pins. Needs a browser session on wokwi.com and a public broker |
| Mosquitto with TLS + ACL | **Not executed here** (Mosquitto/Docker not installed). Configuration and ACL generator provided. The same paho client code was tested against the amqtt broker |
| PostgreSQL | **Not executed here.** Settings and docker-compose provided. The code uses only portable ORM features (partial unique constraints are supported by PostgreSQL and SQLite) |
| FCM push delivery | Integration code present. Requires the operator's Firebase project. Status recorded per notification (`NOT_CONFIGURED` until then) |
| Mobile app on a device/emulator | Static analysis + widget tests only. No interactive device session was run |
