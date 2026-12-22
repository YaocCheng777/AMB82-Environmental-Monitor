from __future__ import annotations

import csv
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend import app as dashboard
from backend.llm_advisor import AdvisorError, OllamaAdvisor, SECTION_KEYS
from backend.anomaly import ThresholdMonitor


def snapshot(temp: float = 26.93, humidity: float = 58.55, online: bool = True,
             status: str | None = None) -> dict:
    violations = []
    if temp > 30:
        violations.append({"label": "溫度過高"})
    elif temp < 18:
        violations.append({"label": "溫度過低"})
    if humidity > 70:
        violations.append({"label": "濕度過高"})
    elif humidity < 40:
        violations.append({"label": "濕度過低"})
    return {
        "status": status or ("pending" if violations else "normal"),
        "device_online": online,
        "last_update": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "device_id": "amb82-test",
        "values": {"temperature_c": temp, "humidity_pct": humidity, "pressure_hpa": 1012.3},
        "thresholds": {"temperature_low_c": 18, "temperature_high_c": 30,
                       "humidity_low_pct": 40, "humidity_high_pct": 70},
        "instantaneous_violations": violations, "active_event": None,
        "pending_count": len(violations), "normal_recovery_count": 0,
    }


class FakeAdvisor(OllamaAdvisor):
    def __init__(self, saved_path: Path, installed: bool = True, started: bool = True):
        super().__init__(saved_path=saved_path)
        self.installed = installed
        self.started = started
        self.requests: list[tuple[str, dict | None]] = []

    def _request_json(self, path: str, payload: dict | None = None) -> dict:
        self.requests.append((path, payload))
        if not self.started:
            raise AdvisorError("ollama_unavailable", "Ollama 尚未啟動。")
        if path == "/api/tags":
            return {"models": [{"name": self.model_name}] if self.installed else []}
        content = {key: f"測試：{key}" for key in SECTION_KEYS}
        return {"message": {"content": json.dumps(content, ensure_ascii=False)}}


class OllamaAdvisorTests(unittest.TestCase):
    def test_normal_uses_python_without_ollama(self):
        with tempfile.TemporaryDirectory() as folder:
            advisor = FakeAdvisor(Path(folder) / "last.json")
            result = advisor.analyze(snapshot())
            self.assertIn("不需要額外開啟設備", result["sections"]["建議開啟的設備"])
            self.assertEqual(advisor.requests, [])

    def test_temperature_humidity_and_composite_scenarios_send_real_snapshot(self):
        cases = [(30.31, 55.07, "溫度過高"), (17.2, 55.0, "溫度過低"),
                 (25.0, 90.1, "濕度過高"), (25.0, 35.0, "濕度過低"),
                 (30.35, 90.1, "溫度過高")]
        with tempfile.TemporaryDirectory() as folder:
            for index, (temp, humidity, expected) in enumerate(cases):
                advisor = FakeAdvisor(Path(folder) / f"{index}.json")
                advisor.analyze(snapshot(temp, humidity))
                self.assertEqual([path for path, _ in advisor.requests], ["/api/tags", "/api/chat"])
                prompt = advisor.requests[-1][1]["messages"][1]["content"]
                self.assertIn(str(temp), prompt)
                self.assertIn(str(humidity), prompt)
                self.assertIn(expected, prompt)
                self.assertIn('"temperature_limits_c": {\n    "low": 18,\n    "high": 30', prompt)
                self.assertIn('"humidity_limits_pct": {\n    "low": 40,\n    "high": 70', prompt)
                self.assertEqual(advisor.requests[-1][1]["options"]["temperature"], 0.1)
                self.assertFalse(advisor.requests[-1][1]["stream"])
                self.assertFalse(advisor.requests[-1][1]["think"])

    def test_offline_rejects_without_call_or_saved_result(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "last.json"
            advisor = FakeAdvisor(path)
            with self.assertRaises(AdvisorError) as raised:
                advisor.analyze(snapshot(online=False, status="offline"))
            self.assertEqual(raised.exception.code, "device_offline")
            self.assertFalse(advisor.requests)
            self.assertFalse(path.exists())

    def test_ollama_unavailable_and_missing_model_are_clear(self):
        with tempfile.TemporaryDirectory() as folder:
            stopped = FakeAdvisor(Path(folder) / "stopped.json", started=False)
            with self.assertRaises(AdvisorError) as raised:
                stopped.analyze(snapshot(31, 60))
            self.assertEqual(raised.exception.code, "ollama_unavailable")
            missing = FakeAdvisor(Path(folder) / "missing.json", installed=False)
            with self.assertRaises(AdvisorError) as raised:
                missing.analyze(snapshot(31, 60))
            self.assertEqual(raised.exception.code, "model_not_installed")
            self.assertEqual(len(missing.requests), 1)

    def test_saved_advice_reloads_without_touching_sensor_csv(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "last.json"
            advisor = FakeAdvisor(path)
            result = advisor.analyze(snapshot())
            self.assertEqual(OllamaAdvisor(saved_path=path).status()["last_recommendation"], result)

    def test_flask_status_and_offline_api(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            csv_path = root / "environment.csv"
            now = datetime.now(timezone.utc).replace(microsecond=0)
            with csv_path.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream)
                writer.writerow(["timestamp", "device_id", "temperature_c", "humidity_pct", "pressure_hpa", "uptime_ms"])
                writer.writerow([now.isoformat(), "amb82-test", "26.93", "58.55", "1014.2", "1000"])
            old_csv, old_monitor, old_advisor = dashboard.CSV_PATH, dashboard.anomaly_monitor, dashboard.llm_advisor
            dashboard.CSV_PATH = csv_path
            dashboard.anomaly_monitor = ThresholdMonitor(root / "thresholds.json", root / "state.json", root / "events.csv")
            dashboard.llm_advisor = FakeAdvisor(root / "last.json")
            try:
                client = dashboard.app.test_client()
                self.assertEqual(client.get("/api/llm/status").status_code, 200)
                self.assertEqual(client.post("/api/llm/analyze").status_code, 200)
                self.assertEqual(csv_path.read_text(encoding="utf-8").count("\n"), 2)
                old = now - timedelta(seconds=30)
                with csv_path.open("w", newline="", encoding="utf-8") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(["timestamp", "device_id", "temperature_c", "humidity_pct", "pressure_hpa", "uptime_ms"])
                    writer.writerow([old.isoformat(), "amb82-test", "26.93", "58.55", "1014.2", "2000"])
                response = client.post("/api/llm/analyze")
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.get_json()["error"]["code"], "device_offline")
            finally:
                dashboard.CSV_PATH, dashboard.anomaly_monitor, dashboard.llm_advisor = old_csv, old_monitor, old_advisor


if __name__ == "__main__":
    unittest.main()
