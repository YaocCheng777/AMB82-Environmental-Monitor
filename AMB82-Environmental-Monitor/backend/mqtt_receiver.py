"""Append validated AMB82 MQTT readings to a local CSV file."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


TOPIC_DEFAULT = "environment/amb82/sensor"
CSV_FIELDS = (
    "timestamp",
    "device_id",
    "temperature_c",
    "humidity_pct",
    "pressure_hpa",
    "uptime_ms",
)
PROJECT_ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = PROJECT_ROOT / "data" / "environment_data.csv"


def _number(payload: dict[str, Any], name: str, low: float, high: float) -> float:
    value = payload.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a JSON number")
    number = float(value)
    if not math.isfinite(number) or not low <= number <= high:
        raise ValueError(f"{name} is outside the valid range")
    return number


def parse_payload(raw: bytes | str) -> dict[str, Any]:
    """Decode and validate the firmware's sensor payload; return CSV values."""
    try:
        decoded = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        payload = json.loads(decoded)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise ValueError("payload root must be a JSON object")

    device_id = payload.get("device_id")
    if not isinstance(device_id, str) or not device_id.strip() or len(device_id) > 64:
        raise ValueError("device_id must be a non-empty string of at most 64 characters")

    uptime_ms = payload.get("uptime_ms")
    if isinstance(uptime_ms, bool) or not isinstance(uptime_ms, int) or uptime_ms < 0:
        raise ValueError("uptime_ms must be a non-negative JSON integer")

    return {
        "device_id": device_id,
        "temperature_c": _number(payload, "temperature_c", -40.0, 85.0),
        "humidity_pct": _number(payload, "humidity_pct", 0.0, 100.0),
        "pressure_hpa": _number(payload, "pressure_hpa", 300.0, 1100.0),
        "uptime_ms": uptime_ms,
    }


def append_csv_row(values: dict[str, Any], csv_path: Path = CSV_PATH) -> str:
    """Append one row, adding the header only to a new/empty file."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    needs_header = not csv_path.exists() or csv_path.stat().st_size == 0
    timestamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")
    row = {"timestamp": timestamp, **values}
    with csv_path.open("a", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=CSV_FIELDS, extrasaction="ignore")
        if needs_header:
            writer.writeheader()
        writer.writerow(row)
        output.flush()
    return timestamp


def run(host: str, port: int, topic: str) -> None:
    # Import lazily so schema/JSON validation can be tested without installing
    # the network dependency, and report a clear setup instruction if missing.
    try:
        import paho.mqtt.client as mqtt
    except ImportError as exc:
        raise RuntimeError("paho-mqtt is missing; run: python -m pip install -r requirements.txt") from exc

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id="amb82-csv-receiver",
        protocol=mqtt.MQTTv311,
    )
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def on_connect(mqtt_client, _userdata, _flags, reason_code, _properties):
        if reason_code.is_failure:
            print(f"MQTT connect failed: {reason_code}", flush=True)
            return
        result, _mid = mqtt_client.subscribe(topic, qos=0)
        if result == mqtt.MQTT_ERR_SUCCESS:
            print(f"Connected to {host}:{port}; subscribed to {topic}", flush=True)
        else:
            print(f"Subscribe request failed: rc={result}", flush=True)

    def on_disconnect(_mqtt_client, _userdata, _disconnect_flags, reason_code, _properties):
        if reason_code.is_failure:
            print(f"MQTT disconnected ({reason_code}); reconnecting automatically", flush=True)

    def on_message(_mqtt_client, _userdata, message):
        try:
            values = parse_payload(message.payload)
            timestamp = append_csv_row(values)
        except (ValueError, OSError, csv.Error) as exc:
            print(f"Rejected message on {message.topic}: {exc}", flush=True)
            return

        print(
            f"{timestamp}  {values['device_id']}  "
            f"T={values['temperature_c']:.2f} C  "
            f"RH={values['humidity_pct']:.2f}%  "
            f"P={values['pressure_hpa']:.2f} hPa  CSV=appended",
            flush=True,
        )

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message

    while True:
        try:
            client.connect(host, port, keepalive=60)
            client.loop_forever()
            print("MQTT loop stopped; reconnecting in 3 seconds", flush=True)
            time.sleep(3)
        except KeyboardInterrupt:
            print("Receiver stopped.", flush=True)
            client.disconnect()
            return
        except OSError as exc:
            print(f"Broker unavailable at {host}:{port}: {exc}; retrying in 3 seconds", flush=True)
            time.sleep(3)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="192.168.1.104", help="Mosquitto broker IPv4/hostname")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--topic", default=TOPIC_DEFAULT)
    args = parser.parse_args()

    try:
        run(args.host, args.port, args.topic)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
