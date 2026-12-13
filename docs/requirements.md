# Software Requirements Specification – ECOSMART RWANDA

Version 1.0 · 2026-11-18

## 1. Introduction

### 1.1 Purpose
ECOSMART RWANDA is an IoT-based platform that monitors household and main collection bins, measures waste
weight (kg) and fill level (%), automates collection requests, coordinates collectors, main-bin managers and
truck drivers, and reports on waste flows across geographical zones in Rwanda.

### 1.2 Scope
* Smart bins: ESP32 + load cell/HX711 + HC-SR04 ultrasonic + optional temperature sensor (physical or simulated).
* Communication: MQTT (Mosquitto, TLS in production) and an authenticated HTTP fallback.
* Backend: Django REST API, PostgreSQL, rule engine, notifications, reports.
* Clients: web dashboard (administration and monitoring) and Android app (all field roles).

### 1.3 Definitions
| Term | Meaning |
|---|---|
| Household bin | Bin issued to a household. Each household has one perishable and one non-perishable bin |
| Main bin | Large bin at a collection point that receives household waste |
| Fill level | `(bin_height − distance) / bin_height × 100`, clamped to 0–100 |
| Weight utilisation | `current_weight / max_weight × 100` (not clamped; >100 % means overload) |
| Collection request (CR) | Request to empty one household bin |
| Truck request (MBR) | Request to empty a main bin with a truck |
| Ledger | One of four separate weight records: collected, transferred, transported, delivered |

## 2. Overall description

### 2.1 User roles
`SUPER_ADMIN`, `ADMIN`, `PLATFORM_STAFF`, `ZONE_MANAGER`, `WASTE_COLLECTOR`, `MAIN_BIN_MANAGER`, `DRIVER`, `HOUSEHOLD`.

### 2.2 Operating environment
* Server: Linux, Python 3.12+, PostgreSQL 14+, Mosquitto 2.x (Docker Compose provided).
* Web: current Chrome/Edge/Firefox/Safari, desktop to phone width.
* Mobile: Android 6.0+ (API 23).
* Devices: ESP32 (Arduino core 2.x/3.x), Wi-Fi.

### 2.3 Constraints and assumptions
* Unreliable connectivity is expected, so devices and the collector/driver app buffer data and replay it idempotently.
* Firebase, SMTP and TLS certificates are provided by the operator. Without them the system runs with in-app notifications only.
* Wokwi has no load-cell part suitable for this project, so simulation mode uses a potentiometer that produces the same payload.

## 3. Use cases

```mermaid
flowchart LR
  SA([Super Admin]) & AD([Admin]) & ST([Platform Staff]) & ZM([Zone Manager])
  WC([Waste Collector]) & MB([Main Bin Manager]) & DR([Driver]) & HH([Household]) & DEV([ESP32 device])

  subgraph System[ECOSMART RWANDA]
    UC1(Manage administrators & settings)
    UC2(Register zones, households, bins, devices)
    UC3(Assign staff to zones, drivers to vehicles)
    UC4(Monitor zones, bins, sensors, devices)
    UC5(Send telemetry / heartbeat)
    UC6(Auto-create collection request)
    UC7(Assign / reassign collector)
    UC8(Accept, collect, confirm with QR)
    UC9(Transfer waste to main bin)
    UC10(Request truck for main bin)
    UC11(Assign truck & driver)
    UC12(Pickup & delivery)
    UC13(View bins, history, schedule)
    UC14(Submit service request)
    UC15(Reports & analytics, CSV/PDF)
    UC16(Receive notifications)
    UC17(Audit logs)
  end

  SA --> UC1 & UC17
  AD --> UC2 & UC3 & UC15 & UC17
  SA --> UC2
  ST --> UC4 & UC7 & UC11 & UC15
  AD --> UC4 & UC11
  ZM --> UC4 & UC7 & UC15
  DEV --> UC5 --> UC6
  WC --> UC8 & UC9
  MB --> UC10
  DR --> UC12
  HH --> UC13 & UC14
  WC & MB & DR & HH & ZM & ST --> UC16
```

### 3.1 Main use case descriptions

| ID | Use case | Actor | Main flow | Alternative / exceptions |
|---|---|---|---|---|
| UC5 | Send telemetry | Device | Device publishes JSON on `…/telemetry`. Backend authenticates the device, checks the device↔bin↔zone assignment, de-duplicates, validates, stores the reading and updates the bin status | Unknown device or mismatched bin/zone: rejected and an AUTH_FAILURE event is logged. Invalid values: REJECTED or FLAGGED and staff are alerted |
| UC6 | Auto collection request | System | Bin reaches FULL. Inside a transaction with the bin row locked, a CR is created if none is open. The bin becomes COLLECTION_REQUESTED, the collector responsible for the bin is assigned (else the zone collector with the fewest open tasks), and notifications are sent | No collector for the bin or the zone: supervisors notified "needs a collector"; assigned automatically once one is given the bin or zone. Repeated FULL readings: the existing CR is returned |
| UC8 | Confirm collection | Collector | Accept, "on the way", optional QR scan, weight (sensor or manual), confirm. A CollectionRecord is created and the bin becomes COLLECTED | Offline: queued with `client_event_id` and original time, replayed later and never duplicated. QR mismatch or overweight value: rejected |
| UC9 | Transfer | Collector | Choose a main bin of the same category in the same zone. The transfer is recorded, the main-bin ledger updated and the CR becomes TRANSFERRED | Category mismatch, other zone, main bin full, or weight above collected + tolerance: rejected |
| — | Verification | System | The first valid reading after collection is attached to the CR. If the bin is no longer full and the waste was transferred, the CR becomes COMPLETED | Still ≥ 80 %: "verification failed" alert, and a new request if FULL |
| UC10–12 | Main bin pickup | Manager, staff, driver | Main bin FULL creates an MBR (PENDING). Manager requests a truck, staff assign vehicle + driver (capacity checked), driver accepts → departs → picks up (weight) → delivers (facility accepting the category) → COMPLETED | Trucks are never dispatched without a human decision. Capacity exceeded or driver not assigned to the vehicle: rejected |
| — | Offline detection | System | A device silent for longer than `iot.offline_after_seconds` becomes OFFLINE (event + alert). Its next message restores it | One late message never marks a device offline. An MQTT last-will is logged only |

## 4. Functional requirements (traceability)

| Req. (prompt §) | Implementation |
|---|---|
| RBAC, 8 roles, backend enforcement (§4) | `apps/accounts/models.py`, `apps/core/permissions.py`, `apps/core/scoping.py`, tests `apps/core/tests_api.py::RbacTests` |
| Geography & zones (§5) | `apps/locations`, `apps/zones`, map page with zone polygons |
| Households, 2 bins each (§6) | `apps/households`, `bins.services.provision_household_bins` |
| Bin statuses, configurable thresholds, separate weight % (§7) | `apps/bins/services.py`, `SystemSetting` (`bin.threshold.*`) |
| IoT validation & assignment checks (§8) | `apps/iot/services.py` |
| MQTT with reconnect, worker queue, TLS (§9) | `apps/iot/mqtt/client.py`, `run_mqtt_listener` |
| Collection engine, de-duplication, verification (§10) | `apps/collections/services.py`, partial unique constraint |
| Transfers, no double counting, reconciliation (§11) | `apps/transfers/services.py`, `apps/reports/services.py::reconciliation` |
| Main bins and trucks (§12–13) | `MainBinCollectionRequest`, `apps/vehicles` |
| Notifications with de-duplication, FCM, e-mail (§14) | `apps/notifications` |
| Mobile app (§15) | `mobile/ecosmart_app` |
| Web dashboard, 19 pages (§16–17) | `apps/dashboard`, `templates/dashboard` |
| Maps with consent rules (§18) | `/map/`, `MapFeaturesView`, `UserProfile.location_sharing_enabled` |
| Reports, filters, CSV/PDF (§19) | `apps/reports` |
| Offline (§24) | mobile `OfflineQueue`, firmware ring buffer, `client_event_id`, `message_id` |

## 5. Non-functional requirements

| Category | Requirement |
|---|---|
| Security | PBKDF2 password hashing, JWT with rotation and blacklist, CSRF, rate limiting (login, devices, users), HTTPS/HSTS in production, MQTT TLS + per-device ACL, hashed device API keys, audit log |
| Privacy | Household contact numbers are visible only to the assigned collector and supervisors. Live location requires opt-in |
| Reliability | Transactions and row locks on every workflow. Idempotent device and mobile messages. Broker reconnect with back-off |
| Performance | Indexed hot queries (bin/zone/status/time). Pagination (25–200). Dashboards poll every 10–30 s |
| Maintainability | Business logic in services, thin views, declarative dashboard pages, migrations, env-based config |
| Usability | Responsive web (verified at 390 px), consistent colours, loading/empty/error states, confirmation dialogs |

## 6. Permission matrix (summary)

| Capability | SA | AD | PS | ZM | WC | MBM | DR | HH |
|---|---|---|---|---|---|---|---|---|
| Manage administrators | ✔ | | | | | | | |
| Platform settings (all) / thresholds | ✔ / ✔ | – / ✔ | | | | | | |
| Register zones, households, bins, devices, vehicles | ✔ | ✔ | | | | | | |
| View all zones | ✔ | ✔ | ✔ | own | own | own | – | own |
| Assign collector / cancel request | ✔ | ✔ | ✔ | own zone | | | | |
| Accept / collect / transfer | | | | | assigned | | | |
| Request truck | ✔ | ✔ | ✔ | | | ✔ | | |
| Assign truck & driver | ✔ | ✔ | ✔ | | | | | |
| Pickup / delivery | | | | | | | assigned | |
| Own bins, history, schedule, service requests | | | | | | | | ✔ |
| Reports | ✔ | ✔ | ✔ | own zone | | | | |
| Audit logs | ✔ | ✔ | | | | | | |
