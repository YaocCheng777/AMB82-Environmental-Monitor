#pragma once

// Copy this file to config.h. Keep config.h out of version control.
#define WIFI_SSID "YOUR_WIFI_SSID"
#define WIFI_PASSWORD "YOUR_WIFI_PASSWORD"

// Replace these four octets with YOUR_MQTT_BROKER_IP from ipconfig.
// Example only: if YOUR_MQTT_BROKER_IP is 192.168.1.25, use 192, 168, 1, 25.
#define MQTT_BROKER_IP_1 192
#define MQTT_BROKER_IP_2 168
#define MQTT_BROKER_IP_3 1
#define MQTT_BROKER_IP_4 25
#define MQTT_PORT 1883

#define MQTT_TOPIC "environment/amb82/sensor"
#define MQTT_DEVICE_ID "amb82-01"

// Start with Wi-Fi verification. Change to 0 after confirming the board IP.
#define WIFI_ONLY_MODE 1

#define SAMPLE_INTERVAL_MS 2000UL
#define WIFI_RETRY_INTERVAL_MS 10000UL
#define MQTT_RETRY_INTERVAL_MS 5000UL
