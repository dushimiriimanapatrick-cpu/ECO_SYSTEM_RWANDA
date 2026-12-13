# API Documentation – ECOSMART RWANDA

* **Interactive docs:** `GET /api/docs/` (Swagger UI) and `/api/redoc/`. Raw schema: `/api/schema/` or [openapi.yaml](openapi.yaml).
* **Base URL:** `https://<host>/api/`
* **Auth:** `Authorization: Bearer <access>` (JWT, 30 min, refresh 7 days with rotation and blacklist). The web dashboard uses the session cookie + CSRF header.
* **Format:** JSON. Lists are paginated: `{"count", "next", "previous", "results"}`. Use `?page=` and `?page_size=` (max 200).
* **Filtering/search/ordering:** `?field=value`, `?search=text`, `?ordering=-created_at` where supported.
* **Errors:** `400` validation (`{"field": ["message"]}`), business rule (`{"detail": "...", "code": "..."}`, 400/403/409),
  `401` unauthenticated, `403` role not allowed, `404` outside your scope, `429` rate limited.
* **Scoping:** every list and detail response is limited to what the caller's role may see (see the permission matrix in [requirements.md](requirements.md)).

## Authentication — `/api/auth/`

| Method & path | Body | Notes |
|---|---|---|
| `POST register/` | username, password, email, first_name, last_name, phone_number + home: household_name, zone, address_line, latitude, longitude, notes (all optional) | Creates a HOUSEHOLD account and a PENDING household registration; admins and the zone's managers are notified. Zone is found from the GPS point when not given |
| `GET register/options/` | – | Public: active zones for the sign-up form |
| `GET/PATCH registration/` | same home fields | Household: own registration status (PENDING / APPROVED / REJECTED + reason); PATCH corrects and resubmits |
| `POST login/` | username, password | → `{access, refresh, user}` (user includes role, zones, households, vehicle) |
| `POST refresh/` | refresh | → new access + rotated refresh |
| `POST logout/` | refresh, fcm_token? | Blacklists the refresh token, deactivates the push token |
| `GET/PATCH profile/` | email, phone_number, `profile{…}` | Current user |
| `POST change-password/` | current_password, new_password | |
| `POST password-reset/` | email | Always 200 (no account enumeration) |
| `POST password-reset/confirm/` | uid, token, new_password | |
| `POST location/` | latitude, longitude | Collectors/drivers who opted in |

## Registry

| Resource | Endpoints | Write roles |
|---|---|---|
| Users | `GET/POST /users/`, `GET/PATCH /users/{id}/`, `POST /users/{id}/suspend/`, `/activate/` | Admin (Super Admin for admins) |
| Locations | `/locations/provinces/`, `districts/?province=`, `sectors/?district=`, `cells/?sector=`, `villages/?cell=` | Admin |
| Zones | `/zones/`, `/zones/{id}/`, `/zones/{id}/households/`, `/zones/{id}/collectors/`, `/zones/{id}/staff/` | Admin |
| Zone assignments | `/zone-assignments/`, `POST /zone-assignments/{id}/end/` | Admin |
| Household registrations | `GET /household-registrations/?status=PENDING`, `POST\|PATCH /household-registrations/{id}/approve/ {zone, village, household_name, address_line, latitude, longitude, provision_bins, collector}`, `POST /household-registrations/{id}/reject/ {reason}` | List: supervisors (zone managers: their zones). Approve / reject: admins. Approve creates the household, links the account and creates both bins |
| Bin collector | `PATCH /bins/{id}/ {"assigned_collector": id\|null}`, `POST /bins/assign-collector/ {"bins": [ids], "collector": id\|null}`, `POST /households/{id}/assign-collector/ {"collector": id\|null}` (filter `/bins/?assigned_collector=`) | Admin |
| Households | `/households/`, `/households/{id}/`, `/households/{id}/bins/`, `POST …/provision-bins/`, `…/activate/`, `…/deactivate/` | Admin |
| Household accounts | `/household-members/` | Admin |

## Bins and IoT

| Endpoint | Description |
|---|---|
| `GET/POST /bins/` (`category`, `waste_type`, `zone`, `status`, `household`) | Household and main bins. POST with `household` or `collection_point` (zone is derived) |
| `GET /bins/{id}/readings/?since=&valid_only=1` | Sensor history |
| `GET /bins/{id}/history/` | Collection or pickup history |
| `POST /bins/{id}/replace/` · `/maintenance/` · `/decommission/` | Admin operations |
| `GET /main-bins/`, `/main-bins/{id}/readings/`, `/main-bins/{id}/collection-requests/`, `/main-bins/{id}/transfers/` | Main bins |
| `POST /main-bins/{id}/request-truck/` | Main bin manager / staff |
| `/collection-points/` | Main collection points |
| `GET/POST /iot/devices/`, `GET /iot/devices/{id}/status/`, `…/readings/`, `…/events/` | Device registry and health |
| `POST /iot/devices/{id}/rotate-key/` | Returns a new HTTP ingest key once |
| `POST /iot/devices/{id}/command/` `{"command": "TARE"\|"CALIBRATE"\|"REPORT_NOW"\|"SET_INTERVAL"\|"REBOOT", "params": {}}` | Publishes to `ecosmart/devices/{id}/commands` |
| `POST /iot/devices/check-heartbeats/` | Run offline detection now (staff) |
| `GET /iot/readings/`, `GET /iot/events/`, `/iot/sensors/` | Monitoring |
| `GET /iot/simulation/sensors/` | Scenario simulator: zones with their sensors, saved configuration and last result (supervisors) |
| `POST /iot/simulation/run/` `{"scope": "ALL_ZONES"\|"SELECTED_ZONES", "zones": [1], "sensors": [{"device": 5, "actual_fill_percent": 100, "sensor_reading": "FULL"\|"NOT_FULL"}], "apply_to_platform": true}` | Run the virtual sensor scenarios. With `apply_to_platform` (default true) each sensor also sends telemetry through the live pipeline; results then include `reported_fill_percent`, `reading_disposition`, `bin_status_after`, `collection_request_code`. Returns the run with per-sensor `outcome` (`FULL_BIN_DETECTED`, `MISSED_DETECTION`, `FALSE_POSITIVE`, `NORMAL_OPERATION`) and `notification_status` (`SENT`, `SUPPRESSED`, `NONE`) |
| `POST /iot/simulation/reset/` `{"zones": []}` | Reset virtual sensors to untested (history kept; refused while a continuous simulation runs) |
| `GET /iot/simulation/session/` | Latest continuous simulation (`status` RUNNING / STOPPED / COMPLETED / FAILED, cycles, `ends_at`, `next_cycle_at`, `last_run`) |
| `POST /iot/simulation/session/start/` run body + `{"interval_seconds": 5\|10\|30\|60, "duration_minutes": 0\|5\|15\|30\|60\|120, "fill_step": 10}` | Start a continuous simulation on the server (first cycle runs immediately; `duration_minutes` 0 = until stopped) |
| `POST /iot/simulation/session/stop/` | Stop it (the starter or an administrator) |
| `GET /iot/simulation/runs/`, `GET /iot/simulation/runs/{id}/` | Simulation runs (detail includes results) |
| `GET /iot/simulation/results/?date_from=&date_to=&zone=&device=&outcome=&notification_status=&scope=` | Simulation history |

### Device ingest (HTTP alternative to MQTT)

```
POST /api/iot/ingest/            headers: X-Device-Id: ESP32-001, X-Device-Key: <key>
POST /api/iot/ingest/status/
```

Telemetry body (identical to the MQTT payload):

```json
{
  "device_id": "ESP32-001", "bin_id": "BIN-000001", "zone_id": "ZONE-000001", "waste_type": "PERISHABLE",
  "distance_cm": 9.0, "fill_level": 85, "weight_kg": 18.5, "temperature_c": 27.5,
  "battery_percentage": 90, "device_status": "ONLINE", "message_id": "ESP32-001-12-345",
  "timestamp": "2026-11-18T12:00:00Z"
}
```

Responses: `201` accepted · `200` duplicate · `422` rejected/flagged with `issues` · `401` bad key.

```json
{"accepted": true, "disposition": "ACCEPTED", "issues": [], "reading_id": 1042,
 "bin_status": "COLLECTION_ASSIGNED", "collection_request": "CR-000073"}
```

## Collections

| Endpoint | Role | Body |
|---|---|---|
| `GET /collections/requests/?open=1&status=&zone=&bin=&is_delayed=` | scoped | |
| `POST /collections/requests/` | household (own bin), supervisors | `bin_id`, `priority?`, `notes?` (de-duplicated) |
| `POST …/{id}/assign/` | supervisors (own zone) | `collector` |
| `POST …/{id}/accept/` · `/decline/` · `/start/` | assigned collector | `reason` for decline |
| `POST …/{id}/collect/` | assigned collector | `weight_kg?` (default sensor), `collected_at?`, `client_event_id?`, `qr_code?`, `notes?` |
| `POST …/{id}/complete/` | collector (after transfer) or supervisor | |
| `POST …/{id}/cancel/` · `/fail/` | supervisors · collector (fail) | `reason` |
| `POST …/{id}/priority/` | supervisors | `priority` |
| `GET /collections/records/` | scoped | Collection ledger |
| `/collections/schedules/` | admin + zone manager write | `zone, waste_type, weekday, start_time, end_time` |
| `POST /transfers/` | assigned collector | `collection_request, destination_main_bin, weight_kg?, transferred_at?, client_event_id?, qr_code?` |
| `GET /collections/main-bin-requests/?open=1` | scoped | |
| `POST …/{id}/request-truck/` | main bin manager, staff | |
| `POST …/{id}/assign/` | admin, staff | `vehicle, driver` (capacity + driver-vehicle checks) |
| `POST …/{id}/accept/` · `/depart/` · `/pickup/` · `/deliver/` | assigned driver | pickup: `pickup_weight_kg?, client_event_id?`. deliver: `destination, delivered_weight_kg?` |
| `POST …/{id}/cancel/` | admin, staff, main bin manager | `reason` |

**Idempotency:** `client_event_id` makes `collect`, `transfers` and `pickup` safe to replay from the offline queue.
The original action time (`collected_at`, `transferred_at`, `picked_up_at`) is stored next to the server's `synced_at`.

## Fleet

`/vehicles/` (+ `/vehicles/{id}/history/`), `/drivers/`, `/vehicle-assignments/` (+ `/end/`), `/facilities/`.

## Notifications and service requests

| Endpoint | Description |
|---|---|
| `GET /notifications/?is_read=false` | Own notifications |
| `POST /notifications/{id}/read/`, `POST /notifications/read-all/`, `GET /notifications/unread-count/` | |
| `POST /notifications/register-device/` | `{token, platform}` FCM registration |
| `GET/POST /complaints/`, `POST /complaints/{id}/update_status/` | Service requests |

## Reports — `/api/reports/…` (admin, staff, zone manager)

Filters: `start`, `end` (YYYY-MM-DD), `zone`, `waste_type`, `household`, `collector`, `vehicle`, `period=day|week|month`.
Add `export=csv` or `export=pdf` to download.

| Report | Content |
|---|---|
| `waste/` | Four-ledger summary, time series, by zone, by household, reconciliation |
| `collections/` | Status counts, completion rate, average response time, collector and truck performance |
| `zones/` | Households, bins, full bins, open requests, kg per zone |
| `households/` | Registered households, bin assignments, collection frequency |
| `main-bins/` | Weight, fill, utilisation, incoming transfers, pickups |
| `iot/` | Devices online/offline, readings by disposition, failure events |
| `reconciliation/` | Ledger discrepancies |

## Billing — `/api/billing/`

| Method | Path | Who | Notes |
|---|---|---|---|
| GET | `summary/` | household / supervisors | Household: alert (`none`·`due`·`reminder`·`overdue`), open bills, outstanding amount, zone fee. Supervisors: this month's billed/collected totals and overdue count |
| GET | `bills/` | scoped | Filters `status`, `zone`, `household`, `period` |
| POST | `bills/{id}/pay/` | household (MTN_MOMO, AIRTEL_MONEY + `phone_number`); admin/staff/zone manager (also CASH, BANK + `reference`) | Pays the full balance. 201 = paid, 402 = declined by the provider |
| POST | `bills/{id}/waive/` | admin | `reason` required |
| POST | `bills/generate/` | admin | Issue this month's bills and run reminders now |
| GET | `payments/` | scoped | Receipts with provider reference |

Rules: one bill per active household per month at the zone's `monthly_fee` (default setting
`billing.default_monthly_fee`), due on the last day of the month; reminder notification when the month ends unpaid;
`OVERDUE` + payment alert after `billing.grace_days` (5) days. Mobile money uses `BILLING_GATEWAY` (`simulated` in
development: numbers ending in 0000 are declined).

## Other

`GET /health/` (public liveness check, used by the app's *Test connection*), `GET /dashboard/summary/` (role-specific dashboard data), `GET /map/features/` (bins, requests, zones, opted-in
collectors, vehicles), `GET/PATCH /settings/` (thresholds etc.), `GET /audit-logs/`.

## Postman

Import `docs/openapi.yaml` into Postman (*Import → File*) to generate a collection. Set a `baseUrl` variable and
a Bearer token from `POST /api/auth/login/`.
