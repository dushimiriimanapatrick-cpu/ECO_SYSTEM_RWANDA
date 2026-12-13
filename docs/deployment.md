# Installation & Deployment Guide – ECOSMART RWANDA

## 1. Development installation

See the [README quick start](../README.md#quick-start-development-windowslinuxmacos). Summary:

| Step | Command |
|---|---|
| Python env | `cd backend && python -m venv .venv && .venv/Scripts/activate && pip install -r requirements-dev.txt` |
| Config | `cp .env.example .env` (SQLite, local MQTT, DEBUG) |
| Database | `python manage.py migrate` |
| Demo data | `python manage.py seed_demo --history-days 10` (refuses to run with DEBUG=False) |
| Web + API | `python manage.py runserver` → http://127.0.0.1:8000, API docs at `/api/docs/` |
| Broker | Mosquitto (`mosquitto -c iot/mqtt/config/mosquitto.dev.conf`) or `python iot/mqtt/local_broker.py` |
| MQTT ingestion | `python manage.py run_mqtt_listener` (also runs heartbeat/delay checks every 30 s) |
| Simulator | `python iot/simulation/mqtt_simulator.py continuous` |
| Create your own admin | `python manage.py createsuperuser` (role SUPER_ADMIN) |

### PostgreSQL locally
```
DB_ENGINE=postgres  DB_NAME=ecosmart  DB_USER=ecosmart  DB_PASSWORD=…  DB_HOST=localhost
```
then `python manage.py migrate`.

## 2. Production deployment (Docker Compose)

Prerequisites: a Linux server with Docker, a domain (e.g. `ecosmart.example.rw`), TLS certificates for HTTPS and MQTT.

1. **Configuration.** `cp backend/.env.example backend/.env` and set at least:
   * `DJANGO_DEBUG=False`, `DJANGO_SECRET_KEY=<64 random chars>`, `DJANGO_ALLOWED_HOSTS=ecosmart.example.rw`, `DJANGO_CSRF_TRUSTED_ORIGINS=https://ecosmart.example.rw`
   * `DB_PASSWORD=<strong>` (also exported for compose), `MQTT_USERNAME=ecosmart-backend`, `MQTT_PASSWORD=<strong>`
   * optional `FCM_CREDENTIALS_FILE`, `EMAIL_*`, `EMAIL_NOTIFICATIONS_ENABLED=True`
2. **Broker certificates** in `iot/mqtt/certs/` (`ca.crt`, `server.crt`, `server.key`, see its README).
3. **Broker accounts:** create the `passwd` file (backend + one account per device) and generate the ACL
   (see [iot/mqtt/README.md](../iot/mqtt/README.md)).
4. **Start:** `DB_PASSWORD=… docker compose up -d --build`
5. **Admin account:** `docker compose exec web python manage.py createsuperuser`
6. **Reverse proxy:** put nginx/Caddy with HTTPS in front of `web:8000` and forward `X-Forwarded-Proto`.
   Static files are served by WhiteNoise. `/media/` needs a proxy location or object storage.
7. Log in at `https://ecosmart.example.rw/`, open *System settings* and review thresholds and intervals.

Services: `db` (PostgreSQL 16), `mosquitto` (8883 public, 1883 private network), `web` (gunicorn, runs migrations
on start), `mqtt-listener`, `scheduler` (`run_periodic_tasks --loop`).

### Production safety switches
* The app refuses to start with `DEBUG=False` and no secret key.
* With `DEBUG=False`, MQTT **must** use TLS unless `MQTT_ALLOW_INSECURE=True` is set explicitly. Compose sets it only for the
  backend ↔ broker hop inside the private Docker network. Devices always connect on TLS 8883.
* HTTPS redirect, HSTS, secure cookies are enabled automatically when `DEBUG=False`.
* `python manage.py check --deploy` should report only the optional HSTS preload notice.

## 3. Firebase Cloud Messaging (push)

The platform works without it (in-app notifications). To enable push:

1. Create a Firebase project and add an Android app with package `rw.ecosmart.ecosmart_app`.
2. **Mobile:** download `google-services.json` to `mobile/ecosmart_app/android/app/` (git-ignored) and add the
   Google Services Gradle plugin (`id("com.google.gms.google-services")` in `settings.gradle.kts` and `app/build.gradle.kts`).
3. **Server:** create a service-account key (*Project settings → Service accounts*), store it outside the repository,
   set `FCM_CREDENTIALS_FILE=/run/secrets/firebase.json` and `pip install firebase-admin`.
4. The app registers its token via `/api/notifications/register-device/`. Each notification records `push_status`
   (`SENT`, `NO_TOKEN`, `NOT_CONFIGURED`, `FAILED`), so delivery is never assumed.

## 4. Mobile app build

```bash
cd mobile/ecosmart_app
flutter pub get
flutter build apk --release --dart-define=API_BASE_URL=https://ecosmart.example.rw
```

* Release signing: create a keystore and configure `android/key.properties` (git-ignored). The template signs with the debug key until then.
* Plain HTTP is only allowed for `10.0.2.2`/`localhost` (development). Production must use HTTPS.
* **Toolchain note:** Gradle 8.14 (used by the Flutter template) cannot run on JDK 25. If Android Studio ships JDK 25,
  point Flutter to JDK 17/21: `flutter config --jdk-dir "<path to JDK 21>"`.

## 5. Devices

1. Register the bin and device in the dashboard (*IoT devices → New*), assigning the bin.
2. Create the device's broker account (`mosquitto_passwd`) and regenerate the ACL.
3. Fill `config.h` (device/bin/zone codes, `USE_HX711 1`, bin height, max weight) and `secrets.h` (Wi-Fi, broker, password, CA).
4. Flash with Arduino IDE / arduino-cli (board *ESP32 Dev Module*), then tare and calibrate (see [iot_documentation.md](iot_documentation.md)).
5. The device appears ONLINE on the IoT monitoring page after its first message.

## 6. Backups and maintenance

| Task | How |
|---|---|
| Database backup (daily) | `docker compose exec db pg_dump -U ecosmart -Fc ecosmart > backup_$(date +%F).dump`. Keep 30 days off-site |
| Restore | `pg_restore -U ecosmart -d ecosmart --clean backup.dump` |
| Broker data | volume `mqttdata` (persistent sessions). Configuration is in Git (without secrets) |
| Upgrades | `git pull && docker compose up -d --build` (migrations run on start) |
| Monitoring | `docker compose logs -f mqtt-listener` (connection, processed/error counters), *Device events*, *Audit logs* |
| Sensor data growth | `SensorReading` grows ~3 k rows/device/day at 30 s. Archive or partition monthly beyond 12 months |
| Key rotation | Device HTTP keys: *IoT devices → Rotate HTTP key*. MQTT passwords: `mosquitto_passwd`. JWT: change `DJANGO_SECRET_KEY` (logs everyone out) |
