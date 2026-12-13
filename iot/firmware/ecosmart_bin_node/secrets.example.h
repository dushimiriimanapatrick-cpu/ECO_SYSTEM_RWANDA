// Copy this file to secrets.h (git-ignored) and fill in real values.
// NEVER commit secrets.h. Each device should have its own MQTT username/password,
// created on the broker with: mosquitto_passwd /mosquitto/config/passwd <DEVICE_ID>
#pragma once

#define WIFI_SSID      "your-wifi"
#define WIFI_PASSWORD  "your-wifi-password"

#define MQTT_HOST      "192.168.1.10"     // broker address reachable from the device
#define MQTT_USERNAME  "ESP32-001"        // = DEVICE_ID
#define MQTT_PASSWORD  "device-specific-password"

// Only needed with MQTT_USE_TLS 1: PEM of the CA that signed the broker certificate.
#define MQTT_CA_CERT   ""
