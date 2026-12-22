"""Flask API and dashboard for the AMB82 environment monitor."""

from __future__ import annotations

import csv
from io import StringIO
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flask import Flask, jsonify, render_template, request, send_file

if __package__ in (None, ""):
    # Support the documented `python backend/app.py` Windows invocation.
    from anomaly import ThresholdMonitor, validate_thresholds
else:
    from backend.anomaly import ThresholdMonitor, validate_thresholds

if __package__ in (None, ""):
    from llm_advisor import AdvisorError, OllamaAdvisor
else:
    from backend.llm_advisor import AdvisorError, OllamaAdvisor


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = PROJECT_ROOT / "data" / "environment_data.csv"
ONLINE_WINDOW_SECONDS = 10
RANGES_SECONDS = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600, "24h": 86400}
FIELDS = ("timestamp", "device_id", "temperature_c", "humidity_pct", "pressure_hpa", "uptime_ms")
VALUE_LIMITS = {
    "temperature_c": (-40.0, 85.0),
    "humidity_pct": (0.0, 100.0),
    "pressure_hpa": (300.0, 1100.0),
}

app = Flask(__name__)
anomaly_monitor = ThresholdMonitor()
llm_advisor = OllamaAdvisor()


def _parse_row(row: dict[str, Any]) -> dict[str, Any] | None:
    """Validate one CSV row; ignore partial rows during concurrent appends."""
    try:
        if None in row or any(row.get(field) is None for field in FIELDS):
            return None
        timestamp_text = row["timestamp"].strip()
        timestamp = datetime.fromisoformat(timestamp_text.replace("Z", "+00:00"))
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=timezone.utc)
        timestamp = timestamp.astimezone(timezone.utc)
        device_id = row["device_id"].strip()
        if not device_id or len(device_id) > 64:
            return None
        parsed: dict[str, Any] = {
            "timestamp": timestamp.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "_time": timestamp,
            "device_id": device_id,
        }
        for field, (low, high) in VALUE_LIMITS.items():
            value = float(row[field])
            if not math.isfinite(value) or not low <= value <= high:
                return None
            parsed[field] = value
        uptime = int(row["uptime_ms"])
        if uptime < 0 or str(uptime) != row["uptime_ms"].strip():
            return None
        parsed["uptime_ms"] = uptime
        return parsed
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def read_readings(path: Path | None = None) -> tuple[list[dict[str, Any]], str | None]:
    """Read a consistent best-effort snapshot; skip any incomplete tail row."""
    source_path = CSV_PATH if path is None else Path(path)
    if not source_path.exists():
        return [], None
    readings: list[dict[str, Any]] = []
    try:
        # Take one byte snapshot, then discard a non-newline-terminated tail.
        # DictReader otherwise accepts an unfinished last row as a record.
        content = source_path.read_bytes()
        if content and not content.endswith(b"\n"):
            last_newline = content.rfind(b"\n")
            content = content[:last_newline + 1] if last_newline >= 0 else b""
        text = content.decode("utf-8-sig")
        reader = csv.DictReader(StringIO(text, newline=""), strict=True)
        if reader.fieldnames is None or not set(FIELDS).issubset(reader.fieldnames):
            return [], "CSV header is missing required fields"
        for row in reader:
            parsed = _parse_row(row)
            if parsed is not None:
                readings.append(parsed)
    except (OSError, csv.Error, UnicodeError) as exc:
        # A malformed/incomplete final record can happen while the receiver
        # appends. Keep parsed records and report the read issue to callers.
        return readings, str(exc)
    readings.sort(key=lambda item: item["_time"])
    return readings, None


def public_reading(reading: dict[str, Any] | None) -> dict[str, Any] | None:
    if reading is None:
        return None
    return {field: reading[field] for field in FIELDS}


def state_for(readings: list[dict[str, Any]], read_error: str | None = None) -> dict[str, Any]:
    latest = readings[-1] if readings else None
    now = datetime.now(timezone.utc)
    age = (now - latest["_time"]).total_seconds() if latest else None
    online = age is not None and 0 <= age <= ONLINE_WINDOW_SECONDS
    return {
        "has_data": latest is not None,
        "online": online,
        "status": "online" if online else ("waiting" if latest is None else "offline"),
        "latest": public_reading(latest),
        "last_update": latest["timestamp"] if latest else None,
        "age_seconds": round(max(0.0, age), 1) if age is not None else None,
        "received_count": len(readings),
        "stale_after_seconds": ONLINE_WINDOW_SECONDS,
        "read_error": read_error,
    }


@app.get("/")
def dashboard():
    return render_template("index.html")


@app.get("/api/latest")
def api_latest():
    readings, error = read_readings()
    return jsonify(state_for(readings, error))


@app.get("/api/status")
def api_status():
    readings, error = read_readings()
    state = state_for(readings, error)
    return jsonify({key: state[key] for key in (
        "has_data", "online", "status", "last_update", "age_seconds",
        "received_count", "stale_after_seconds", "read_error",
    )})


def selected_window() -> tuple[str, int]:
    key = request.args.get("range", "1h")
    if key not in RANGES_SECONDS:
        key = "1h"
    return key, RANGES_SECONDS[key]


@app.get("/api/history")
def api_history():
    range_key, seconds = selected_window()
    readings, error = read_readings()
    now = datetime.now(timezone.utc)
    cutoff = now.timestamp() - seconds
    selected = [row for row in readings if row["_time"].timestamp() >= cutoff]
    return jsonify({
        "range": range_key,
        "window_seconds": seconds,
        "generated_at": now.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "count": len(selected),
        "samples": [public_reading(row) for row in selected],
        "read_error": error,
    })


@app.get("/api/statistics")
def api_statistics():
    range_key, seconds = selected_window()
    readings, error = read_readings()
    cutoff = datetime.now(timezone.utc).timestamp() - seconds
    selected = [row for row in readings if row["_time"].timestamp() >= cutoff]
    fields = VALUE_LIMITS.keys()
    stats: dict[str, Any] = {}
    for field in fields:
        values = [row[field] for row in selected]
        stats[field] = None if not values else {
            "min": min(values),
            "max": max(values),
            "avg": sum(values) / len(values),
        }
    return jsonify({"range": range_key, "count": len(selected), "statistics": stats, "read_error": error})


@app.get("/api/download")
def api_download():
    if not CSV_PATH.exists():
        return jsonify({"error": "目前尚無 CSV 感測資料可下載。"}), 404
    return send_file(CSV_PATH, mimetype="text/csv; charset=utf-8", as_attachment=True,
                     download_name="environment_data.csv", conditional=True)


@app.get("/api/anomaly/latest")
def api_anomaly_latest():
    readings, error = read_readings()
    device_state = state_for(readings, error)
    return jsonify(anomaly_monitor.snapshot(readings, device_state))


@app.get("/api/anomaly/status")
def api_anomaly_status():
    readings, error = read_readings()
    device_state = state_for(readings, error)
    snapshot = anomaly_monitor.snapshot(readings, device_state)
    return jsonify({key: snapshot[key] for key in (
        "status", "device_online", "last_update", "thresholds", "pending_count",
        "pending_start_timestamp", "required_count", "normal_recovery_count", "active_event",
        "settings_error", "read_error",
    )})


@app.get("/api/anomaly/history")
def api_anomaly_history():
    range_key, seconds = selected_window()
    readings, error = read_readings()
    device_state = state_for(readings, error)
    anomaly_monitor.process_new_samples(readings)
    events = anomaly_monitor.history(seconds)
    return jsonify({
        "status": device_state["status"], "range": range_key,
        "count": len(events), "events": events, "read_error": error,
    })


@app.get("/api/anomaly/thresholds")
def api_anomaly_thresholds():
    return jsonify({"thresholds": dict(anomaly_monitor.thresholds), "settings_error": anomaly_monitor.settings_error})


@app.post("/api/anomaly/thresholds")
def api_update_anomaly_thresholds():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "請提供 JSON object 格式的門檻設定。"}), 400
    try:
        candidate = payload.get("thresholds", payload)
        validated = validate_thresholds(candidate)
        result = anomaly_monitor.update_thresholds(validated)
    except (ValueError, OSError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"saved": True, "thresholds": result})


@app.get("/api/llm/status")
def api_llm_status():
    return jsonify(llm_advisor.status())


@app.post("/api/llm/analyze")
def api_llm_analyze():
    readings, error = read_readings()
    device_state = state_for(readings, error)
    snapshot = anomaly_monitor.snapshot(readings, device_state)
    try:
        return jsonify(llm_advisor.analyze(snapshot))
    except AdvisorError as exc:
        return jsonify({"error": {"code": exc.code, "message": str(exc)}}), exc.http_status


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
