# Database Design – ECOSMART RWANDA

PostgreSQL in production (SQLite allowed for development). All tables are created by Django migrations
(`python manage.py migrate`). Weights use `DECIMAL` and timestamps are timezone-aware (UTC stored, Africa/Kigali displayed).

## 1. ER diagram

```mermaid
erDiagram
  USER ||--|| USER_PROFILE : has
  USER ||--o{ ZONE_ASSIGNMENT : "assigned as"
  USER ||--o{ HOUSEHOLD_MEMBER : "member of"
  USER ||--o| DRIVER_PROFILE : "is driver"
  USER ||--o{ VEHICLE_ASSIGNMENT : drives
  USER ||--o{ NOTIFICATION : receives
  USER ||--o{ DEVICE_TOKEN : "FCM tokens"

  PROVINCE ||--o{ DISTRICT : contains
  DISTRICT ||--o{ SECTOR : contains
  SECTOR ||--o{ CELL : contains
  CELL ||--o{ VILLAGE : contains
  DISTRICT ||--o{ ZONE : "located in"
  ZONE }o--o{ SECTOR : covers

  ZONE ||--o{ ZONE_ASSIGNMENT : staff
  ZONE ||--o{ HOUSEHOLD : contains
  VILLAGE ||--o{ HOUSEHOLD : "address"
  HOUSEHOLD ||--o{ HOUSEHOLD_MEMBER : accounts
  ZONE ||--o{ MAIN_COLLECTION_POINT : has
  USER ||--o{ MAIN_COLLECTION_POINT : manages

  HOUSEHOLD ||--o{ BIN : "household bins"
  MAIN_COLLECTION_POINT ||--o{ BIN : "main bins"
  ZONE ||--o{ BIN : in
  BIN ||--o{ BIN_ASSIGNMENT : history
  BIN ||--o| IOT_DEVICE : "measured by"
  IOT_DEVICE ||--o{ SENSOR : has
  IOT_DEVICE ||--o{ SENSOR_READING : sends
  BIN ||--o{ SENSOR_READING : about
  IOT_DEVICE ||--o{ DEVICE_EVENT : logs

  BIN ||--o{ COLLECTION_REQUEST : "household bin"
  COLLECTION_REQUEST ||--o{ COLLECTION_TASK : assignments
  COLLECTION_REQUEST ||--o| COLLECTION_RECORD : "ledger 1 · collected"
  COLLECTION_RECORD ||--o| WASTE_TRANSFER : "ledger 2 · transferred"
  BIN ||--o{ WASTE_TRANSFER : "destination main bin"
  ZONE ||--o{ COLLECTION_SCHEDULE : schedules

  BIN ||--o{ MAIN_BIN_COLLECTION_REQUEST : "main bin"
  VEHICLE ||--o{ MAIN_BIN_COLLECTION_REQUEST : "ledger 3 · transported"
  DISPOSAL_FACILITY ||--o{ MAIN_BIN_COLLECTION_REQUEST : "ledger 4 · delivered"
  MAIN_BIN_COLLECTION_REQUEST ||--o{ WASTE_TRANSFER : "removed by"
  VEHICLE ||--o{ VEHICLE_ASSIGNMENT : "driven via"

  HOUSEHOLD ||--o{ COMPLAINT : raises
  USER ||--o{ AUDIT_LOG : performs
  SYSTEM_SETTING }o--|| USER : "updated by"

  BIN {
    string code UK "BIN-000001"
    string category "HOUSEHOLD|MAIN"
    string waste_type "PERISHABLE|NON_PERISHABLE"
    decimal max_weight_kg
    decimal height_cm
    decimal current_weight_kg
    decimal fill_level_percent
    decimal weight_utilization_percent
    string status
    string level_status
    decimal ledger_weight_kg
  }
  SENSOR_READING {
    string message_id "unique per device"
    datetime recorded_at
    decimal weight_kg
    decimal distance_cm
    decimal fill_level_percent
    string disposition "ACCEPTED|FLAGGED|REJECTED|OUT_OF_ORDER"
    json issues
  }
  COLLECTION_REQUEST {
    string code UK "CR-000001"
    string status
    string priority
    datetime deadline
    bool is_delayed
  }
```

## 2. Tables (models)

| # | Model (app) | Purpose | Key constraints |
|---|---|---|---|
| 1 | `User` (accounts) | Account + `role` | unique username |
| 2 | `UserProfile` | Language, notification prefs, location consent | 1:1 user |
| 3–7 | `Province`, `District`, `Sector`, `Cell`, `Village` | Rwanda hierarchy | unique name within parent |
| 8 | `Zone` | Collection zone, GeoJSON boundary | unique name, code `ZONE-nnnnnn` |
| 9 | `ZoneAssignment` | Staff ↔ zone (history kept) | unique active (zone, user, role) |
| 10 | `Household` | Registered household, GPS | code `HH-nnnnnn`, index (zone, status) |
| 11 | `HouseholdMember` | User accounts of a household | unique (household, user). One active primary |
| 12 | `Bin` | Household and main bins, latest state | check: household XOR collection point |
| 13 | `BinAssignment` | Bin ↔ household history | one open assignment per bin |
| 14 | `MainCollectionPoint` | Site of main bins, manager | |
| 15 | `IoTDevice` | ESP32 node, hashed API key, connectivity | unique device_id, 1:1 bin |
| 16 | `Sensor` | Sensors per device + calibration | unique (device, type) |
| 17 | `SensorReading` | Immutable telemetry history | unique (device, message_id), indexes (bin, time) |
| — | `DeviceEvent` | Online/offline, alerts, auth failures, commands | |
| 18 | `CollectionRequest` | Household bin request | **partial unique: one open request per bin** |
| 19 | `CollectionTask` | Each assignment of a request to a collector | |
| 20 | `WasteTransfer` | Household → main bin | 1:1 collection record, unique client_event_id |
| 21 | `CollectionRecord` | Confirmed collection (offline-safe) | 1:1 request, unique client_event_id |
| 22 | `MainBinCollectionRequest` | Truck pickup | **partial unique: one open truck request per main bin** |
| 23 | `Vehicle` | Truck, capacity, status, GPS | unique registration |
| 24 | `DriverProfile` | Licence etc. | 1:1 user |
| 25 | `VehicleAssignment` | Driver ↔ vehicle | one active per vehicle and per driver |
| — | `DisposalFacility` | Destination, accepted categories | |
| 26 | `Notification` | In-app notification, push/e-mail status | `dedupe_key` per recipient |
| — | `DeviceToken` | FCM tokens | unique token |
| 27 | `Complaint` | Service requests | |
| 28 | `CollectionSchedule` | Weekly schedule per zone and category | |
| 29 | Report service | `apps/reports/services.py` aggregates (no table) | |
| 30 | `AuditLog` | Append-only audit trail | indexes (object_type, object_id) |
| 31 | `SystemSetting` | Thresholds and intervals editable at runtime | unique key |

## 3. Status sets

* **Bin:** EMPTY, NORMAL, FILLING, ALMOST_FULL, FULL (measured, stored in `level_status`); COLLECTION_REQUESTED,
  COLLECTION_ASSIGNED, COLLECTED, OFFLINE, MAINTENANCE (workflow, in `status`). Workflow statuses are never
  overwritten by routine readings. `COLLECTED` is replaced by the first fresh reading.
* **Collection request:** PENDING → ASSIGNED → ACCEPTED → ON_THE_WAY → COLLECTED → TRANSFERRED → COMPLETED. Also CANCELLED, FAILED.
* **Truck request:** PENDING → TRUCK_REQUESTED → ASSIGNED → ACCEPTED → ON_ROUTE → PICKED_UP → (DELIVERED) COMPLETED. Also CANCELLED, FAILED.
* **Vehicle:** AVAILABLE, ASSIGNED, ON_ROUTE, COLLECTING, UNAVAILABLE, MAINTENANCE.

## 4. Accounting rules (no double counting)

| Ledger | Source | Used for |
|---|---|---|
| 1 Collected from households | `CollectionRecord.weight_kg` | **The only "waste collected" total** in dashboards and reports |
| 2 Transferred to main bins | `WasteTransfer.weight_kg` | Main bin ledger, reconciliation |
| 3 Transported by trucks | `MainBinCollectionRequest.pickup_weight_kg` | Fleet reports |
| 4 Delivered to facilities | `MainBinCollectionRequest.delivered_weight_kg` | Facility reports |

`reports.services.reconciliation()` reports collected-but-not-transferred waste, transfer vs collection,
pickup vs included transfers and delivery vs pickup differences above `transfer.reconciliation_tolerance_percent`.

## 5. Data retention and deletion

Operational records are never hard-deleted through the API. Users are suspended, households deactivated,
bins decommissioned and assignments ended (with timestamps). `SensorReading` keeps all messages, including rejected
ones, for diagnostics. Partition or archive by month in PostgreSQL when volumes grow (see deployment guide).
