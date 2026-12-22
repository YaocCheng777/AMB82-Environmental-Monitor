#pragma once

// Local placeholder configuration. Replace these values before Wi-Fi testing.
#define WIFI_SSID "iam0618"
#define WIFI_PASSWORD "iam06180618"

// Use the Windows PC LAN IPv4 address shown by ipconfig.
#define MQTT_BROKER_IP_1 192
#define MQTT_BROKER_IP_2 168
#define MQTT_BROKER_IP_3 1
#define MQTT_BROKER_IP_4 104
#define MQTT_PORT 1883

#define MQTT_TOPIC "environment/amb82/sensor"
#define MQTT_DEVICE_ID "amb82-01"

// 1 = Wi-Fi-only test, 0 = publish to MQTT.
#define WIFI_ONLY_MODE 0

#define SAMPLE_INTERVAL_MS 2000UL
#define WIFI_RETRY_INTERVAL_MS 10000UL
#define MQTT_RETRY_INTERVAL_MS 5000UL
