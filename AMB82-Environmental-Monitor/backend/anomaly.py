"""Persistent, time-ordered threshold anomaly monitor for BME280 CSV readings."""

from __future__ import annotations

import csv
import json
import math
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SETTINGS_PATH = PROJECT_ROOT / "config" / "anomaly_thresholds.json"
STATE_PATH = PROJECT_ROOT / "data" / "anomaly_state.json"
EVENTS_PATH = PROJECT_ROOT / "data" / "threshold_anomaly_events.csv"
SAMPLE_GAP_SECONDS = 10.0
CONFIRMATION_SAMPLES = 3

DEFAULT_THRESHOLDS = {
    "temperature_low_c": 18.0,
    "temperature_high_c": 30.0,
    "humidity_low_pct": 40.0,
    "humidity_high_pct": 70.0,
}
EVENT_FIELDS = (
    "event_id", "device_id", "started_at", "confirmed_at", "recovered_at",
    "anomaly_types", "start_temperature_c", "start_humidity_pct", "start_pressure_hpa",
    "last_temperature_c", "last_humidity_pct", "last_pressure_hpa",
    "recovery_temperature_c", "recovery_humidity_pct", "recovery_pressure_hpa",
)
VALUE_FIELDS = ("temperature_c", "humidity_pct", "pressure_hpa")


def parse_timestamp(value: Any) -> datetime | None:
    try:
        result = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if result.tzinfo is None:
            result = result.replace(tzinfo=timezone.utc)
        return result.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def public_timestamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def validate_thresholds(candidate: Any) -> dict[str, float]:
    if not isinstance(candidate, dict):
        raise ValueError("設定內容必須是 JSON object。")
    validated: dict[str, float] = {}
    bounds = {
        "temperature_low_c": (-40.0, 85.0), "temperature_high_c": (-40.0, 85.0),
        "humidity_low_pct": (0.0, 100.0), "humidity_high_pct": (0.0, 100.0),
    }
    for name, (minimum, maximum) in bounds.items():
        value = candidate.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} 必須是數值。")
        number = float(value)
        if not math.isfinite(number) or not minimum <= number <= maximum:
            raise ValueError(f"{name} 超出允許範圍 {minimum:g}–{maximum:g}。")
        validated[name] = number
    if validated["temperature_low_c"] >= validated["temperature_high_c"]:
        raise ValueError("溫度下限必須低於溫度上限。")
    if validated["humidity_low_pct"] >= validated["humidity_high_pct"]:
        raise ValueError("濕度下限必須低於濕度上限。")
    return validated


def threshold_violations(reading: dict[str, Any], thresholds: dict[str, float]) -> list[dict[str, str]]:
    violations: list[dict[str, str]] = []
    checks = (
        ("temperature_c", "temperature_low_c", lambda value, limit: value < limit, "temperature_low", "溫度過低"),
        ("temperature_c", "temperature_high_c", lambda value, limit: value > limit, "temperature_high", "溫度過高"),
        ("humidity_pct", "humidity_low_pct", lambda value, limit: value < limit, "humidity_low", "濕度過低"),
        ("humidity_pct", "humidity_high_pct", lambda value, limit: value > limit, "humidity_high", "濕度過高"),
    )
    for field, threshold_name, predicate, code, label in checks:
        if predicate(float(reading[field]), thresholds[threshold_name]):
            violations.append({"code": code, "label": label, "field": field})
    return violations


def values_of(reading: dict[str, Any]) -> dict[str, float]:
    return {field: float(reading[field]) for field in VALUE_FIELDS}


def _atomic_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=f".{path.stem}-", suffix=".tmp", delete=False) as output:
            temp_path = output.name
            json.dump(payload, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp_path, path)
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


class ThresholdMonitor:
    def __init__(self, settings_path: Path = SETTINGS_PATH, state_path: Path = STATE_PATH,
                 events_path: Path = EVENTS_PATH) -> None:
        self.settings_path = Path(settings_path)
        self.state_path = Path(state_path)
        self.events_path = Path(events_path)
        self._lock = threading.RLock()
        self.thresholds = dict(DEFAULT_THRESHOLDS)
        self.settings_error: str | None = None
        self._load_settings()
        self._initialized_from_state = False
        self.last_processed_timestamp: str | None = None
        self.pending_count = 0
        self.pending_start: dict[str, Any] | None = None
        self.pending_types: dict[str, str] = {}
        self.normal_count = 0
        self.active_event: dict[str, Any] | None = None
        self._load_state()

    def _load_settings(self) -> None:
        if not self.settings_path.exists():
            try:
                _atomic_json(self.settings_path, {"version": 1, "thresholds": self.thresholds})
            except OSError as exc:
                self.settings_error = str(exc)
            return
        try:
            payload = json.loads(self.settings_path.read_text(encoding="utf-8"))
            self.thresholds = validate_thresholds(payload.get("thresholds"))
            self.settings_error = None
        except (OSError, json.JSONDecodeError, AttributeError, ValueError) as exc:
            self.thresholds = dict(DEFAULT_THRESHOLDS)
            self.settings_error = f"門檻設定無法讀取，使用預設值：{exc}"

    def _load_state(self) -> None:
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
            self.last_processed_timestamp = state.get("last_processed_timestamp")
            self.pending_count = max(0, min(CONFIRMATION_SAMPLES - 1, int(state.get("pending_count", 0))))
            self.pending_start = state.get("pending_start")
            self.pending_types = dict(state.get("pending_types", {}))
            self.normal_count = max(0, min(CONFIRMATION_SAMPLES - 1, int(state.get("normal_count", 0))))
            self.active_event = state.get("active_event")
            self._initialized_from_state = bool(self.last_processed_timestamp or self.active_event)
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            # Re-seed from the current CSV rather than risk replaying an invalid cursor.
            self._initialized_from_state = False

    def _save_state(self) -> None:
        _atomic_json(self.state_path, {
            "version": 1,
            "last_processed_timestamp": self.last_processed_timestamp,
            "pending_count": self.pending_count,
            "pending_start": self.pending_start,
            "pending_types": self.pending_types,
            "normal_count": self.normal_count,
            "active_event": self.active_event,
        })

    def update_thresholds(self, candidate: Any) -> dict[str, float]:
        validated = validate_thresholds(candidate)
        with self._lock:
            _atomic_json(self.settings_path, {"version": 1, "thresholds": validated})
            self.thresholds = validated
            self.settings_error = None
            self.pending_count = 0
            self.pending_start = None
            self.pending_types = {}
            self.normal_count = 0
            self._initialized_from_state = bool(self.last_processed_timestamp or self.active_event)
            self._save_state()
            return dict(self.thresholds)

    def _read_open_event(self) -> dict[str, Any] | None:
        try:
            with self.events_path.open("r", newline="", encoding="utf-8-sig") as source:
                rows = list(csv.DictReader(source))
            for row in reversed(rows):
                if row.get("event_id") and not row.get("recovered_at"):
                    event: dict[str, Any] = {
                        "event_id": row["event_id"], "device_id": row.get("device_id", "amb82-01"),
                        "started_at": row["started_at"], "confirmed_at": row["confirmed_at"],
                        "recovered_at": None,
                        "anomaly_types": [value for value in row.get("anomaly_types", "").split("|") if value],
                    }
                    for prefix in ("start", "last", "recovery"):
                        values = {}
                        for field in VALUE_FIELDS:
                            raw = row.get(f"{prefix}_{field}", "")
                            values[field] = float(raw) if raw else None
                        event[f"{prefix}_values"] = values
                    return event
        except (FileNotFoundError, OSError, csv.Error, UnicodeError, ValueError):
            return None
        return None

    def _event_row(self, event: dict[str, Any]) -> dict[str, Any]:
        row: dict[str, Any] = {
            "event_id": event["event_id"], "device_id": event["device_id"],
            "started_at": event["started_at"], "confirmed_at": event["confirmed_at"],
            "recovered_at": event.get("recovered_at") or "",
            "anomaly_types": "|".join(event.get("anomaly_types", [])),
        }
        for prefix in ("start", "last", "recovery"):
            values = event.get(f"{prefix}_values") or {}
            for field in VALUE_FIELDS:
                value = values.get(field)
                row[f"{prefix}_{field}"] = "" if value is None else value
        return row

    def _append_event(self, event: dict[str, Any]) -> None:
        self.events_path.parent.mkdir(parents=True, exist_ok=True)
        needs_header = not self.events_path.exists() or self.events_path.stat().st_size == 0
        with self.events_path.open("a", newline="", encoding="utf-8") as output:
            writer = csv.DictWriter(output, fieldnames=EVENT_FIELDS)
            if needs_header:
                writer.writeheader()
            writer.writerow(self._event_row(event))
            output.flush()
            os.fsync(output.fileno())

    def _update_event(self, event: dict[str, Any]) -> None:
        rows: list[dict[str, Any]] = []
        if self.events_path.exists():
            with self.events_path.open("r", newline="", encoding="utf-8-sig") as source:
                rows = list(csv.DictReader(source))
        replacement = self._event_row(event)
        found = False
        for row in rows:
            if row.get("event_id") == event["event_id"]:
                row.update(replacement)
                found = True
                break
        if not found:
            rows.append(replacement)
        self.events_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile("w", newline="", encoding="utf-8", dir=self.events_path.parent,
                                             prefix=".events-", suffix=".tmp", delete=False) as output:
                temp_path = output.name
                writer = csv.DictWriter(output, fieldnames=EVENT_FIELDS)
                writer.writeheader()
                writer.writerows(rows)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temp_path, self.events_path)
        finally:
            if temp_path and os.path.exists(temp_path):
                os.unlink(temp_path)

    def _normalise_rows(self, readings: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by_timestamp: dict[datetime, dict[str, Any]] = {}
        for reading in readings:
            stamp = reading.get("_time") or parse_timestamp(reading.get("timestamp"))
            if not isinstance(stamp, datetime):
                continue
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            stamp = stamp.astimezone(timezone.utc)
            try:
                values = values_of(reading)
            except (KeyError, TypeError, ValueError):
                continue
            if not all(math.isfinite(value) for value in values.values()):
                continue
            clean = {
                "_time": stamp, "timestamp": public_timestamp(stamp),
                "device_id": str(reading.get("device_id", "amb82-01")), **values,
            }
            by_timestamp[stamp] = clean
        return [by_timestamp[stamp] for stamp in sorted(by_timestamp)]

    def _process_reading(self, reading: dict[str, Any]) -> None:
        violations = threshold_violations(reading, self.thresholds)
        violation_map = {item["code"]: item["label"] for item in violations}
        if self.active_event:
            if violations:
                self.normal_count = 0
                self.active_event["anomaly_types"] = list(dict.fromkeys(
                    self.active_event.get("anomaly_types", []) + list(violation_map.values())
                ))
                self.active_event["last_values"] = values_of(reading)
            else:
                self.normal_count += 1
                if self.normal_count >= CONFIRMATION_SAMPLES:
                    self.active_event["recovered_at"] = reading["timestamp"]
                    self.active_event["recovery_values"] = values_of(reading)
                    self._update_event(self.active_event)
                    self.active_event = None
                    self.normal_count = 0
            return

        if not violations:
            self.pending_count = 0
            self.pending_start = None
            self.pending_types = {}
            self.normal_count = min(CONFIRMATION_SAMPLES, self.normal_count + 1)
            return

        self.normal_count = 0
        if self.pending_count == 0:
            self.pending_start = {"timestamp": reading["timestamp"], "device_id": reading["device_id"],
                                  "values": values_of(reading)}
        self.pending_count += 1
        self.pending_types.update(violation_map)
        if self.pending_count >= CONFIRMATION_SAMPLES:
            pending = self.pending_start or {"timestamp": reading["timestamp"], "device_id": reading["device_id"],
                                             "values": values_of(reading)}
            event_id = f"{pending['device_id']}|{pending['timestamp']}"
            self.active_event = {
                "event_id": event_id, "device_id": pending["device_id"],
                "started_at": pending["timestamp"], "confirmed_at": reading["timestamp"],
                "recovered_at": None, "anomaly_types": list(self.pending_types.values()),
                "start_values": pending["values"], "last_values": values_of(reading),
                "recovery_values": {field: None for field in VALUE_FIELDS},
            }
            self._append_event(self.active_event)
            self.pending_count = 0
            self.pending_start = None
            self.pending_types = {}

    def process_new_samples(self, readings: list[dict[str, Any]]) -> None:
        with self._lock:
            rows = self._normalise_rows(readings)
            if not self._initialized_from_state:
                self.active_event = self.active_event or self._read_open_event()
                if rows:
                    if self.active_event:
                        self.last_processed_timestamp = self.active_event.get("confirmed_at")
                    else:
                        # Seed only the newest observation so the first live alert
                        # still needs two further violating samples for confirmation.
                        self.last_processed_timestamp = rows[-1]["timestamp"]
                        self._process_reading(rows[-1])
                self._initialized_from_state = True
                self._save_state()
                return

            cursor = parse_timestamp(self.last_processed_timestamp) if self.last_processed_timestamp else None
            new_rows = [row for row in rows if cursor is None or row["_time"] > cursor]
            previous_time = cursor
            for reading in new_rows:
                if previous_time is not None and (reading["_time"] - previous_time).total_seconds() > SAMPLE_GAP_SECONDS:
                    self.pending_count = 0
                    self.pending_start = None
                    self.pending_types = {}
                    self.normal_count = 0
                self._process_reading(reading)
                self.last_processed_timestamp = reading["timestamp"]
                previous_time = reading["_time"]
            if new_rows or not self.state_path.exists():
                self._save_state()

    def snapshot(self, readings: list[dict[str, Any]], device_state: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self.process_new_samples(readings)
            rows = self._normalise_rows(readings)
            latest = rows[-1] if rows else None
            violations = threshold_violations(latest, self.thresholds) if latest else []
            if not device_state["online"]:
                status = "offline" if device_state["has_data"] else "waiting"
            elif self.active_event:
                status = "anomaly"
            elif violations:
                status = "pending"
            else:
                status = "normal"
            return {
                "status": status,
                "device_online": device_state["online"],
                "last_update": latest["timestamp"] if latest else None,
                "device_id": latest["device_id"] if latest else None,
                "values": values_of(latest) if latest else None,
                "instantaneous_violations": violations,
                "thresholds": dict(self.thresholds),
                "pending_count": self.pending_count,
                "pending_start_timestamp": self.pending_start.get("timestamp") if self.pending_start else None,
                "required_count": CONFIRMATION_SAMPLES,
                "normal_recovery_count": self.normal_count,
                "active_event": dict(self.active_event) if self.active_event else None,
                "settings_error": self.settings_error,
                "read_error": device_state.get("read_error"),
            }

    def history(self, seconds: int) -> list[dict[str, Any]]:
        cutoff = datetime.now(timezone.utc).timestamp() - seconds
        result: list[dict[str, Any]] = []
        try:
            with self.events_path.open("r", newline="", encoding="utf-8-sig") as source:
                for row in csv.DictReader(source):
                    try:
                        started = parse_timestamp(row.get("started_at"))
                        if started is None or started.timestamp() < cutoff:
                            continue
                        def number(name: str) -> float | None:
                            value = row.get(name, "")
                            return float(value) if value not in (None, "") else None
                        result.append({
                            "event_id": row["event_id"], "device_id": row["device_id"],
                            "started_at": row["started_at"], "confirmed_at": row["confirmed_at"],
                            "recovered_at": row.get("recovered_at") or None,
                            "anomaly_types": [value for value in row.get("anomaly_types", "").split("|") if value],
                            "start_values": {field: number(f"start_{field}") for field in VALUE_FIELDS},
                            "last_values": {field: number(f"last_{field}") for field in VALUE_FIELDS},
                            "recovery_values": {field: number(f"recovery_{field}") for field in VALUE_FIELDS},
                            "active": not bool(row.get("recovered_at")),
                        })
                        if self.active_event and self.active_event.get("event_id") == row.get("event_id"):
                            result[-1]["active"] = True
                            result[-1]["last_values"] = self.active_event.get("last_values")
                            result[-1]["anomaly_types"] = self.active_event.get("anomaly_types", result[-1]["anomaly_types"])
                    except (KeyError, ValueError):
                        continue
        except (FileNotFoundError, OSError, csv.Error, UnicodeError):
            return []
        result.sort(key=lambda event: event["started_at"])
        return result
