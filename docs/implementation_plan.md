# ECOSMART RWANDA – Implementation Plan

## 0. Environment findings (2026-11-18)

| Item | Finding | Decision |
|---|---|---|
| Project directory | Empty: new project | Fresh monorepo (`backend/`, `mobile/`, `iot/`, `docs/`, `scripts/`) |
| Python | 3.13 | Django 5.2 LTS + DRF |
| Flutter / Dart | 3.41 / 3.11 | Flutter Android app in `mobile/ecosmart_app` |
| PostgreSQL | Not installed locally | SQLite by default in development; PostgreSQL selected with `DB_ENGINE=postgres` env vars and used in `docker-compose.yml` |
| Mosquitto / Docker | Not installed locally | Production config in `iot/mqtt/`; local end-to-end MQTT tests use `amqtt` (pure-Python broker, dev only) |

## 1. Architecture decisions

* **Single backend, many clients.** The Django web dashboard (session auth) and the Flutter app (JWT) call the same service layer and DB.
* **Business logic in services.** Ingestion, bin status, collection, transfer and notification rules live in `apps/<app>/services.py`, never in views or templates.
* **One ingestion pipeline, two transports.** MQTT (`run_mqtt_listener`) and HTTP (`POST /api/iot/ingest/`) both call `apps.iot.services.ingest_telemetry()`.
* **Near-real-time through polling.** Dashboards poll JSON endpoints every 10–15 s. Django Channels is not needed for this load, which keeps the stack small (prompt §2: "Channels only where required").
* **Periodic jobs without Celery.** `run_periodic_tasks` handles heartbeat/offline detection, delayed collections and escalation. It runs as a loop or from cron/Task Scheduler.
* **RBAC on the backend.** Every API queryset is scoped by role in `apps.core.scoping`, and DRF permission classes guard actions.
* **Accounting.** Household collection, main-bin transfer, truck pickup and facility delivery are separate ledgers. "Total waste collected" counts only household `CollectionRecord`s, plus nothing else, so a transfer never counts twice. The reconciliation report compares the ledgers.

## 2. Phases

| # | Phase | Deliverables |
|---|---|---|
| 1 | Design | `docs/architecture.md`, `database_design.md` (ER), `requirements.md` (SRS + use cases), permissions matrix |
| 2 | Backend foundation | settings/env, CustomUser + roles, JWT auth, RBAC, locations, zones, households |
| 3 | Bins & IoT | Bin, MainCollectionPoint, IoTDevice, Sensor, SensorReading, validation, fill/weight calc, MQTT service, heartbeat |
| 4 | Collections | CollectionRequest engine (dedupe), tasks, records, transfers, main-bin requests, vehicles/drivers |
| 5 | Web dashboard | Role dashboards, 19 management pages, IoT monitor, map, reports (CSV/PDF), audit, settings |
| 6 | Mobile | Flutter app: auth, role navigation, household/collector/zone manager/main-bin manager/driver screens, offline queue |
| 7 | Notifications & maps | In-app notifications, FCM integration structure, email, Leaflet/OSM maps |
| 8 | IoT | ESP32 firmware (physical + simulation modes), Wokwi projects, Python MQTT simulator, scenarios 1–7 |
| 9 | QA | Django test suite, API tests, e2e workflow script, Flutter tests |
| 10 | Deployment | docker-compose, Mosquitto TLS/ACL, production settings, deployment guide |

## 3. Status (2026-11-18)

| Phase | Status | Evidence |
|---|---|---|
| 1 Design | Done | `docs/requirements.md`, `architecture.md`, `database_design.md` |
| 2 Backend foundation | Done | 15 Django apps, migrations, JWT, RBAC scoping |
| 3 Bins & IoT | Done | ingestion pipeline, MQTT listener, heartbeat detection, device keys, ACL generator |
| 4 Collections | Done | request engine, transfers, trucks, vehicles; 45 backend tests |
| 5 Web dashboard | Done | 30 management pages + dashboard/IoT/map/analytics/reports; browser-tested |
| 6 Mobile | Done (not run on a device) | Flutter app, `flutter analyze` clean, 12 tests |
| 7 Notifications & maps | Done; FCM needs operator's Firebase project | in-app + push status + e-mail; Leaflet/OSM web, flutter_map mobile |
| 8 IoT simulation & firmware | Done; physical hardware untested | firmware, 4 Wokwi projects, simulator, scenarios 1–7 pass (MQTT + HTTP) |
| 9 QA | Done | `docs/testing_documentation.md` |
| 10 Deployment | Prepared, not executed (no Docker here) | `docker-compose.yml`, Mosquitto TLS/ACL config, `docs/deployment.md` |

### Remaining / recommended next steps
1. Test on real hardware (HX711 calibration, HC-SR04 echo divider, enclosure) and in the Wokwi web simulator.
2. Deploy with Docker on a server with PostgreSQL + Mosquitto TLS; run `check --deploy`; configure backups.
3. Create the Firebase project, add `google-services.json`, enable the Google Services Gradle plugin, set `FCM_CREDENTIALS_FILE`.
4. Release signing key for the Android app; user acceptance testing with each role on real phones.
5. Optional: Kinyarwanda/French translations (profile already stores the preferred language), WebSockets if polling load grows.
