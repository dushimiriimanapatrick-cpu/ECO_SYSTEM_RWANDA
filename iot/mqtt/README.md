# MQTT

| File | Use |
|---|---|
| `config/mosquitto.conf` | Production Mosquitto 2.x: no anonymous access, password file, ACL, TLS listener 8883 |
| `config/mosquitto.dev.conf` | Local development only (anonymous, no TLS) |
| `certs/` | CA / server certificates (not committed, see certs/README.md) |
| `local_broker.py` | Pure-Python development broker (amqtt) for machines without Mosquitto |

## Accounts and ACL (production)

```bash
# one account for the backend and one per device (password stays on the broker and in the device's secrets.h)
mosquitto_passwd -c iot/mqtt/config/passwd ecosmart-backend
mosquitto_passwd    iot/mqtt/config/passwd ESP32-001
# ACL from the device registry: each device may only publish to its own bin topics
python backend/manage.py generate_mosquitto_acl --output iot/mqtt/config/acl
docker compose restart mosquitto
```

Re-generate the ACL whenever devices are registered or moved to another bin.
