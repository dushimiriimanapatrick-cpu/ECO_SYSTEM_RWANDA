# System Architecture – ECOSMART RWANDA

## 1. Layers

```mermaid
flowchart TB
  subgraph L1[Layer 1 · IoT hardware]
    HB[Household bin node<br/>ESP32 + HC-SR04 + HX711/load cell + DHT22]
    MBN[Main bin node<br/>ESP32 + HC-SR04 + HX711]
    SIM[Simulator / Wokwi<br/>same payload]
  end
  subgraph L2[Layer 2 · Communication]
    MQ[(Mosquitto 2.x<br/>TLS 8883 · per-device ACL)]
    HTTP[HTTPS ingest<br/>/api/iot/ingest/]
  end
  subgraph L3[Layer 3 · Backend - Django]
    LST[MQTT listener service<br/>paho · worker threads · reconnect]
    ING[Ingestion pipeline<br/>auth → assignment check → dedupe → validate]
    RULES[Rule engine<br/>bin status · collection · transfer · trucks]
    NOTIF[Notifications<br/>in-app · FCM · e-mail]
    REP[Reports & reconciliation]
    API[REST API · DRF · JWT/session · RBAC scoping]
    SCHED[Periodic tasks<br/>heartbeats · delays]
  end
  subgraph L4[Layer 4 · Data]
    DB[(PostgreSQL)]
  end
  subgraph L5[Layer 5 · User interfaces]
    WEB[Web dashboard<br/>admin · staff · zone manager]
    APP[Flutter app<br/>household · collector · driver · managers]
  end
  HB & MBN & SIM -- MQTT QoS1 --> MQ
  SIM -. HTTP + device key .-> HTTP
  MQ --> LST --> ING
  HTTP --> ING
  ING --> RULES --> NOTIF
  RULES & ING & REP & API --> DB
  SCHED --> RULES
  API <--> WEB & APP
  NOTIF -- push --> APP
  API -- commands --> MQ
```

**Design decisions**

* **One ingestion pipeline, two transports.** MQTT and HTTP both call `apps.iot.services.ingest_telemetry`.
* **Business logic in services.** `bins/services.py`, `collections/services.py`, `transfers/services.py`, `iot/services.py`.
  Views, templates and the mobile app only call them.
* **Near-real-time by polling** (10–30 s) instead of WebSockets. The load is low and it keeps the stack small.
  Django Channels can be added later without changing the services.
* **Periodic jobs without Celery.** `run_periodic_tasks --loop` (or the listener's built-in interval) handles heartbeats
  and delayed collections.
* **RBAC by queryset scoping.** `apps/core/scoping.py` decides what each role can list or fetch. Objects outside
  that scope return 404.

## 2. Data flow diagram (level 1)

```mermaid
flowchart LR
  D[Smart bin] -- telemetry/status/alerts --> P1((1 Ingest & validate))
  P1 -- readings --> S1[(Sensor readings)]
  P1 -- latest state --> S2[(Bins)]
  P1 --> P2((2 Evaluate thresholds))
  P2 -- new request --> S3[(Collection / truck requests)]
  P2 --> P5((5 Notify))
  C[Collector] -- accept · collect · transfer --> P3((3 Collection workflow))
  P3 --> S3 & S4[(Collection records)] & S5[(Transfers)]
  P3 --> P5
  DR[Driver] -- pickup · delivery --> P4((4 Truck workflow))
  M[Main bin manager] -- request truck --> P4
  A[Admin / staff] -- assign truck --> P4
  P4 --> S3 & S2
  P5 --> S6[(Notifications)] --> U[All users]
  S1 & S3 & S4 & S5 --> P6((6 Reports & reconciliation)) --> A
```

## 3. IoT communication

```mermaid
sequenceDiagram
  autonumber
  participant ESP as ESP32 node
  participant B as Mosquitto
  participant L as MQTT listener
  participant S as Ingestion + rules
  participant DB as PostgreSQL
  participant N as Notifications
  ESP->>B: CONNECT (user=device id, LWT on …/status)
  ESP->>B: SUBSCRIBE ecosmart/devices/{id}/commands
  loop every REPORT_INTERVAL_S
    ESP->>B: PUBLISH QoS1 …/zones/{zone}/bins/{bin}/telemetry {json}
    B->>L: deliver (persistent session)
    L->>S: worker thread: dispatch_mqtt_message
    S->>DB: verify device ↔ bin ↔ zone, dedupe message_id
    S->>DB: store SensorReading, update Bin (row lock)
    alt bin FULL and no open request
      S->>DB: create CollectionRequest + assign collector
      S->>N: notify household, collector, supervisors
    end
  end
  ESP->>B: PUBLISH …/status (heartbeat every 60 s)
  Note over S: no message for iot.offline_after_seconds → OFFLINE + alert
  S-->>B: PUBLISH ecosmart/devices/{id}/commands {"command":"TARE"}
  B-->>ESP: command
```

If MQTT is unreachable, the node keeps up to 20 readings in RAM with their original timestamp and `message_id`
and flushes them on reconnect. The backend stores late readings as `OUT_OF_ORDER` without overwriting newer state.

## 4. Activity – household collection

```mermaid
flowchart TD
  A[Reading received] --> B{Valid & from the<br/>registered device?}
  B -- no --> B1[Reject/flag · event · alert staff] --> Z((end))
  B -- yes --> C[Store reading · update bin]
  C --> D{Level status}
  D -- ALMOST_FULL first time --> D1[Notify household] --> Z
  D -- FULL --> E{Open request<br/>for bin?}
  E -- yes --> Z
  E -- no --> F[Create request · bin = COLLECTION_REQUESTED]
  F --> G{Collector available in zone?}
  G -- no --> G1[Alert supervisors] --> H
  G -- yes --> H[Assign · notify collector + household]
  H --> I[Collector accepts → on the way]
  I --> J{Collected?}
  J -- no --> J1[Mark failed · new urgent request] --> Z
  J -- yes --> K[Confirm weight / QR · record created · bin = COLLECTED]
  K --> L[Transfer to main bin of same category & zone]
  L --> M[Main bin ledger += weight · request TRANSFERRED]
  M --> N{Fresh reading shows<br/>bin emptied?}
  N -- yes --> O[Request COMPLETED]
  N -- no --> P[Verification failed alert · new request if FULL]
```

## 5. Activity – main bin collection

```mermaid
flowchart TD
  A[Main bin reading / transfer] --> B{FULL?}
  B -- no --> C{ALMOST_FULL first time?} -- yes --> C1[Notify manager + staff]
  B -- yes --> D[Create truck request PENDING · notify manager, staff]
  D --> E[Manager: request truck → TRUCK_REQUESTED]
  E --> F[Staff: choose vehicle + driver]
  F --> G{Driver assigned to vehicle<br/>and capacity OK?}
  G -- no --> F
  G -- yes --> H[ASSIGNED · vehicle ASSIGNED · notify driver]
  H --> I[Driver accepts → departs ON_ROUTE]
  I --> J[Pickup: weight recorded · ledger reset · transfers linked]
  J --> K[Delivery: facility accepting the category]
  K --> L[COMPLETED · vehicle AVAILABLE]
  L --> M[Next sensor reading verifies main bin]
```

## 6. Deployment view

See [deployment.md](deployment.md). `docker-compose.yml` runs `db` (PostgreSQL 16), `mosquitto`, `web` (gunicorn),
`mqtt-listener` and `scheduler` from the same backend image. A TLS reverse proxy (nginx/Caddy) terminates HTTPS in front of `web`.
