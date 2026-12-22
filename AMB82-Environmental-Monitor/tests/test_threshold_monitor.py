from __future__ import annotations

import csv
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend import app as dashboard
from backend.anomaly import DEFAULT_THRESHOLDS, ThresholdMonitor, validate_thresholds


def sample(when: datetime, temp: float = 26.93, humidity: float = 58.55,
           pressure: float = 1014.5, device: str = "amb82-test") -> dict:
    return {
        "timestamp": when.isoformat(timespec="milliseconds"), "_time": when,
        "device_id": device, "temperature_c": temp, "humidity_pct": humidity,
        "pressure_hpa": pressure, "uptime_ms": int(when.timestamp() * 1000),
    }


def online_state(readings: list[dict], online: bool = True) -> dict:
    latest = readings[-1] if readings else None
    return {
        "online": online, "has_data": latest is not None,
        "status": "online" if online else ("offline" if latest else "waiting"),
        "read_error": None,
    }


class ThresholdMonitorTests(unittest.TestCase):
    def make_monitor(self, root: Path) -> ThresholdMonitor:
        return ThresholdMonitor(root / "thresholds.json", root / "state.json", root / "events.csv")

    def initialize(self, monitor: ThresholdMonitor) -> datetime:
        monitor.process_new_samples([])
        return datetime.now(timezone.utc).replace(microsecond=0)

    def send(self, monitor: ThresholdMonitor, rows: list[dict]) -> dict:
        monitor.process_new_samples(rows)
        return monitor.snapshot(rows, online_state(rows))

    def test_normal_reference_values_and_pressure_does_not_trigger(self):
        with tempfile.TemporaryDirectory() as folder:
            monitor = self.make_monitor(Path(folder))
            start = self.initialize(monitor)
            rows = []
            for index in range(3):
                rows.append(sample(start + timedelta(seconds=2 * index), 26.93, 58.55, 900.0))
                state = self.send(monitor, rows)
            self.assertEqual(state["status"], "normal")
            self.assertEqual(state["instantaneous_violations"], [])
            self.assertFalse(monitor.events_path.exists())

    def test_three_high_temperature_samples_create_one_event_despite_repeat_polls(self):
        with tempfile.TemporaryDirectory() as folder:
            monitor = self.make_monitor(Path(folder))
            start = self.initialize(monitor)
            rows = [sample(start + timedelta(seconds=i * 2), 30.31, 55.07) for i in range(3)]
            monitor.process_new_samples(rows[:1])
            self.assertEqual(monitor.snapshot(rows[:1], online_state(rows[:1]))["status"], "pending")
            monitor.process_new_samples(rows[1:])
            for _ in range(4):
                state = monitor.snapshot(rows, online_state(rows))
                self.assertEqual(state["status"], "anomaly")
            events = monitor.history(3600)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0]["anomaly_types"], ["溫度過高"])
            self.assertEqual(events[0]["started_at"], rows[0]["timestamp"].replace("+00:00", "Z"))
            self.assertTrue(events[0]["active"])

    def test_high_temp_and_humidity_low_thresholds_and_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            monitor = self.make_monitor(Path(folder))
            start = self.initialize(monitor)
            rows = [sample(start + timedelta(seconds=2 * index), 30.35, 90.10) for index in range(3)]
            state = self.send(monitor, rows)
            self.assertEqual(state["status"], "anomaly")
            self.assertEqual(set(state["active_event"]["anomaly_types"]), {"溫度過高", "濕度過高"})
            recovery = [sample(start + timedelta(seconds=6 + 2 * index), 26.93, 58.55) for index in range(3)]
            state = self.send(monitor, rows + recovery)
            self.assertEqual(state["status"], "normal")
            events = monitor.history(3600)
            self.assertEqual(len(events), 1)
            self.assertFalse(events[0]["active"])
            self.assertEqual(events[0]["recovered_at"], recovery[-1]["timestamp"].replace("+00:00", "Z"))
            self.assertEqual(events[0]["recovery_values"]["temperature_c"], 26.93)

    def test_low_temperature_and_low_humidity_are_detected(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            monitor = self.make_monitor(root)
            start = self.initialize(monitor)
            cold = [sample(start + timedelta(seconds=2 * index), 17.5, 50) for index in range(3)]
            cold_state = self.send(monitor, cold)
            self.assertIn("溫度過低", cold_state["active_event"]["anomaly_types"])

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            monitor = self.make_monitor(root)
            start = self.initialize(monitor)
            dry = [sample(start + timedelta(seconds=2 * index), 24, 39.5) for index in range(3)]
            dry_state = self.send(monitor, dry)
            self.assertIn("濕度過低", dry_state["active_event"]["anomaly_types"])

    def test_offline_never_reports_normal_and_keeps_last_value_warning(self):
        with tempfile.TemporaryDirectory() as folder:
            monitor = self.make_monitor(Path(folder))
            start = self.initialize(monitor)
            rows = [sample(start + timedelta(seconds=2 * index), 31.0, 72.0) for index in range(3)]
            monitor.process_new_samples(rows)
            state = monitor.snapshot(rows, online_state(rows, online=False))
            self.assertEqual(state["status"], "offline")
            self.assertEqual(len(state["instantaneous_violations"]), 2)

    def test_gap_breaks_pending_streak(self):
        with tempfile.TemporaryDirectory() as folder:
            monitor = self.make_monitor(Path(folder))
            start = self.initialize(monitor)
            first = [sample(start, 31), sample(start + timedelta(seconds=2), 31)]
            monitor.process_new_samples(first)
            latest = sample(start + timedelta(seconds=30), 31)
            state = self.send(monitor, first + [latest])
            self.assertEqual(state["status"], "pending")
            self.assertEqual(state["pending_count"], 1)
            self.assertEqual(len(monitor.history(3600)), 0)

    def test_threshold_validation_persistence_and_reload(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            monitor = self.make_monitor(root)
            changed = {**DEFAULT_THRESHOLDS, "temperature_low_c": 19.5, "humidity_high_pct": 68.0}
            monitor.update_thresholds(changed)
            self.assertEqual(json.loads((root / "thresholds.json").read_text(encoding="utf-8"))["thresholds"], changed)
            reloaded = self.make_monitor(root)
            self.assertEqual(reloaded.thresholds, changed)
            with self.assertRaisesRegex(ValueError, "溫度下限"):
                validate_thresholds({**changed, "temperature_low_c": 31})
            with self.assertRaisesRegex(ValueError, "濕度下限"):
                validate_thresholds({**changed, "humidity_low_pct": 90})

    def test_restart_restores_open_event_and_does_not_duplicate_it(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            monitor = self.make_monitor(root)
            start = self.initialize(monitor)
            rows = [sample(start + timedelta(seconds=2 * index), 31) for index in range(3)]
            self.send(monitor, rows)
            before = len(monitor.history(3600))
            restarted = self.make_monitor(root)
            recovery = [sample(start + timedelta(seconds=6 + 2 * index), 26.0) for index in range(3)]
            state = self.send(restarted, rows + recovery)
            self.assertEqual(state["status"], "normal")
            self.assertEqual(len(restarted.history(3600)), before)
            self.assertFalse(restarted.history(3600)[0]["active"])

    def test_threshold_api_rejects_invalid_order_and_saves_valid_values(self):
        old_monitor = dashboard.anomaly_monitor
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            dashboard.anomaly_monitor = self.make_monitor(root)
            client = dashboard.app.test_client()
            try:
                bad = client.post("/api/anomaly/thresholds", json={
                    "thresholds": {**DEFAULT_THRESHOLDS, "temperature_low_c": 31},
                })
                self.assertEqual(bad.status_code, 400)
                good_values = {**DEFAULT_THRESHOLDS, "temperature_low_c": 19.0}
                good = client.post("/api/anomaly/thresholds", json={"thresholds": good_values})
                self.assertEqual(good.status_code, 200)
                self.assertTrue(good.get_json()["saved"])
                self.assertEqual(client.get("/api/anomaly/thresholds").get_json()["thresholds"], good_values)
            finally:
                dashboard.anomaly_monitor = old_monitor

    def test_repeated_flask_api_polling_processes_each_csv_row_once(self):
        old_csv = dashboard.CSV_PATH
        old_monitor = dashboard.anomaly_monitor
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            csv_path = root / "fixture.csv"
            monitor = self.make_monitor(root)
            dashboard.CSV_PATH = csv_path
            dashboard.anomaly_monitor = monitor
            client = dashboard.app.test_client()
            fields = ("timestamp", "device_id", "temperature_c", "humidity_pct", "pressure_hpa", "uptime_ms")
            try:
                self.assertEqual(client.get("/api/anomaly/latest").get_json()["status"], "waiting")
                start = datetime.now(timezone.utc) - timedelta(seconds=10)

                def append(row: dict) -> None:
                    needs_header = not csv_path.exists()
                    with csv_path.open("a", newline="", encoding="utf-8") as output:
                        writer = csv.DictWriter(output, fieldnames=fields)
                        if needs_header:
                            writer.writeheader()
                        writer.writerow({name: row[name] for name in fields})

                rows = []
                for index in range(3):
                    row = sample(start + timedelta(seconds=index), 30.31, 55.07)
                    rows.append(row)
                    append(row)
                    response = client.get("/api/anomaly/latest").get_json()
                    for _ in range(3):
                        response = client.get("/api/anomaly/latest").get_json()
                self.assertEqual(response["status"], "anomaly")
                self.assertEqual(client.get("/api/anomaly/history?range=1h").get_json()["count"], 1)

                for index in range(3, 6):
                    row = sample(start + timedelta(seconds=index), 26.93, 58.55)
                    rows.append(row)
                    append(row)
                    response = client.get("/api/anomaly/latest").get_json()
                self.assertEqual(response["status"], "normal")
                history = client.get("/api/anomaly/history?range=1h").get_json()
                self.assertEqual(history["count"], 1)
                self.assertFalse(history["events"][0]["active"])
            finally:
                dashboard.CSV_PATH = old_csv
                dashboard.anomaly_monitor = old_monitor


if __name__ == "__main__":
    unittest.main()
