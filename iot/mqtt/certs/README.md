# Broker certificates (not committed)

Place `ca.crt`, `server.crt` and `server.key` here for the TLS listener (port 8883).
For a test CA:

```bash
openssl req -x509 -newkey rsa:4096 -days 3650 -nodes -keyout ca.key -out ca.crt -subj "/CN=ECOSMART MQTT CA"
openssl req -newkey rsa:2048 -nodes -keyout server.key -out server.csr -subj "/CN=mqtt.your-domain.rw"
openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -out server.crt -days 825
```

Devices get `ca.crt` (as `MQTT_CA_CERT` in `secrets.h`); the backend gets it via `MQTT_CA_CERTS`.
Keep `ca.key` offline.
