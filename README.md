# ECOSMART RWANDA

**Smart IoT-based waste collection and management system.**

Smart household bins (perishable + non-perishable) and main collection bins measure **weight (kg)** and
**fill level (%)** with ESP32 nodes. A Django backend validates the telemetry and raises collection requests
automatically. It dispatches collectors, tracks transfers to main bins and truck pickups to processing facilities,
notifies every role and produces reports. Web dashboard + Flutter mobile app, one API, one database.

```
ESP32 (HC-SR04 + HX711/load cell + DHT22) ──MQTT/TLS──► Mosquitto ──► Django MQTT listener ─┐
Simulator / Wokwi ─────────────────────────MQTT or HTTP ─────────────────────────────────────┤
                                                                                             ▼
Flutter app (household · collector · driver · managers) ◄──REST/JWT──► Django + DRF ◄──► PostgreSQL
Web dashboard (admin · staff · zone manager)            ◄──session────┘     │
                                                         FCM push / e-mail ◄┘
```

| Part | Location | Status |
|---|---|---|
| Backend (Django 5.2, DRF, JWT, RBAC, MQTT, reports) | [backend/](backend/) | 45 automated tests passing |
| Web dashboard (Bootstrap 5, Chart.js, Leaflet/OSM) | [backend/templates](backend/templates), [backend/static](backend/static) | Browser-tested for 6 roles |
| Mobile app (Flutter, Android) | [mobile/ecosmart_app](mobile/ecosmart_app) | `flutter analyze` clean, 12 tests passing |
| ESP32 firmware + 4 Wokwi projects | [iot/firmware](iot/firmware), [iot/simulation/wokwi](iot/simulation/wokwi) | See [testing report](docs/testing_documentation.md) |
| Python simulator + scenario runner | [iot/simulation](iot/simulation) | Scenarios 1–7 pass over MQTT and HTTP |
| MQTT (Mosquitto config, ACL generator, dev broker) | [iot/mqtt](iot/mqtt) | |
| Documentation | [docs/](docs/) | |

## Documentation

| Document | Content |
|---|---|
| [docs/requirements.md](docs/requirements.md) | Software Requirements Specification, use cases, permission matrix |
| [docs/architecture.md](docs/architecture.md) | Architecture, data flow, IoT communication, activity diagrams |
| [docs/database_design.md](docs/database_design.md) | ER diagram, tables, constraints, accounting rules |
| [docs/api_documentation.md](docs/api_documentation.md) | REST API reference (live Swagger at `/api/docs/`) |
| [docs/iot_documentation.md](docs/iot_documentation.md) | Hardware, wiring, calibration, MQTT topics, Wokwi, simulator |
| [docs/testing_documentation.md](docs/testing_documentation.md) | Testing report with results |
| [docs/deployment.md](docs/deployment.md) | Installation guide, production deployment, maintenance |
| [docs/user_manual.md](docs/user_manual.md) | User manual per role |

## Quick start (development, Windows/Linux/macOS)

Requirements: Python 3.12+, Flutter 3.35+ (for the app). PostgreSQL, Mosquitto and Docker are optional in development.

```bash
# 1. Backend
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1      # Windows PowerShell  (cmd: .venv\Scripts\activate.bat, Git Bash/macOS/Linux: source .venv/Scripts/activate or .venv/bin/activate)
# Activate in EVERY new terminal. "No module named 'rest_framework_simplejwt'" means the venv is not active.
# If PowerShell blocks the script: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
# (or skip activation and run .\.venv\Scripts\python.exe manage.py ... directly)
pip install -r requirements-dev.txt
cp .env.example .env               # defaults: SQLite, local MQTT, debug
python manage.py migrate
python manage.py seed_demo --history-days 10   # demo zones, households, bins, devices + simulated history
python manage.py runserver                    # http://127.0.0.1:8000  (password for all demo users: EcoSmart#2026)

# 2. MQTT (second terminal) – dev broker if Mosquitto is not installed
python ../iot/mqtt/local_broker.py

# Automatic workflow checks (re-assignment, reminders, truck dispatch, offline devices, billing)
# run inside runserver every minute – no extra terminal needed (ECOSMART_SCHEDULER=1 for gunicorn).

# 3. MQTT ingestion service (third terminal)
python manage.py run_mqtt_listener

# 4. Simulated devices (fourth terminal)
python ../iot/simulation/mqtt_simulator.py continuous --interval 5

# 5. Verify the seven IoT test scenarios end-to-end
python ../iot/simulation/run_scenarios.py --transport mqtt
```

Demo accounts (development only): `superadmin`, `admin`, `staff`, `zonemanager`, `collector1`, `binmanager`,
`driver1`, `household1` … `household12`, all with password `EcoSmart#2026`.

Mobile app:

```bash
cd mobile/ecosmart_app
flutter pub get
flutter run --dart-define=API_BASE_URL=http://10.0.2.2:8000     # Android emulator -> host machine
```

**Real phone:** start Django with `python manage.py runserver 0.0.0.0:8000` (not plain `runserver`, which only
listens on the computer itself), allow Python through the Windows firewall, then in the app tap the **server icon**
on the sign-in screen and enter `http://<computer Wi-Fi IP>:8000` (see `ipconfig`) → *Test connection* → *Save*.
`10.0.2.2` only works on the emulator; on a phone it times out ("Cannot reach the ECOSMART server").

**Billing demo:** `python manage.py migrate && python manage.py seed_billing` adds zone fees and three months of
bills; `household1` and `household7` have an overdue bill so the payment alert can be seen.

## Running tests

```bash
cd backend && python manage.py test apps            # 70 backend/API/RBAC/billing/automation/end-to-end tests
cd mobile/ecosmart_app && flutter analyze && flutter test
python iot/simulation/run_scenarios.py --transport mqtt   # needs server + broker + listener running
```

## Project structure

```
backend/            Django project (config/, apps/<module>/, templates/, static/)
  apps/accounts     users, roles, JWT auth, profile, password reset
  apps/locations    Province > District > Sector > Cell > Village
  apps/zones        zones, staff assignments
  apps/households   households, household accounts
  apps/bins         household & main bins, collection points, status maths
  apps/iot          devices, sensors, readings, ingestion pipeline, MQTT service
  apps/collections  collection requests, tasks, records, schedules, truck requests
  apps/transfers    household -> main bin transfers
  apps/vehicles     vehicles, drivers, assignments, facilities
  apps/notifications in-app + FCM + e-mail notifications
  apps/reports      aggregation service, CSV/PDF exports
  apps/billing      monthly zone-based bills, mobile-money payments, reminders/overdue alerts
  apps/complaints   service requests
  apps/audit        audit log
  apps/dashboard    web dashboard views
mobile/ecosmart_app Flutter app (lib/core, models, services, providers, widgets, screens)
iot/firmware        ESP32 Arduino firmware (physical + simulation mode)
iot/simulation      Python simulator, scenario runner, Wokwi projects
iot/mqtt            Mosquitto config, certificates README, dev broker
docs/               documentation and OpenAPI schema
docker-compose.yml  PostgreSQL + Mosquitto + web + MQTT listener + scheduler
```

## Security notes

* Never commit `.env`, `secrets.h`, Firebase files or certificates (see [.gitignore](.gitignore)).
* Production refuses to start without `DJANGO_SECRET_KEY` and without MQTT TLS (explicit override only for the private Docker network).
* Every API queryset is scoped by role (`apps/core/scoping.py`). The frontend only hides what the backend already forbids.
