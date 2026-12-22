"""On-demand household appliance advice using a local Ollama model."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OLLAMA_URL = "http://127.0.0.1:11434"
MODEL_NAME = "qwen3:8b"
TEMPERATURE = 0.1
TIMEOUT_SECONDS = 120
LAST_RECOMMENDATION_PATH = PROJECT_ROOT / "data" / "llm_last_recommendation.json"
SECTION_KEYS = ("\u76ee\u524d\u74b0\u5883\u72c0\u614b", "\u5efa\u8b70\u958b\u555f\u7684\u8a2d\u5099", "\u5efa\u8b70\u8a2d\u5b9a\u503c", "\u5efa\u8b70\u904b\u8f49\u6642\u9593", "\u5f8c\u7e8c\u8655\u7406\u65b9\u5f0f")

SYSTEM_PROMPT = """\u4f60\u662f\u4e00\u500b\u667a\u6167\u5ba4\u5167\u74b0\u5883\u5bb6\u96fb\u4f7f\u7528\u5efa\u8b70\u52a9\u7406\u3002
\u6839\u64da\u7cfb\u7d71\u63d0\u4f9b\u7684\u5be6\u969b\u6eab\u5ea6\u3001\u6fd5\u5ea6\u53ca\u7570\u5e38\u5224\u65b7\u7d50\u679c\uff0c\u63d0\u4f9b\u7c21\u6f54\u7684\u5bb6\u96fb\u4f7f\u7528\u5efa\u8b70\u3002
\u9075\u5b88\u4ee5\u4e0b\u898f\u5247\uff1a
- \u6eab\u5ea6\u904e\u9ad8\uff1a\u5efa\u8b70\u4f7f\u7528\u51b7\u6c23\uff1b\u6eab\u5ea6\u904e\u4f4e\uff1a\u5efa\u8b70\u4f7f\u7528\u6696\u6c23\u3002
- \u76f8\u5c0d\u6fd5\u5ea6\u904e\u9ad8\uff1a\u5efa\u8b70\u4f7f\u7528\u9664\u6fd5\u6a5f\uff1b\u76f8\u5c0d\u6fd5\u5ea6\u904e\u4f4e\uff1a\u5efa\u8b70\u4f7f\u7528\u52a0\u6fd5\u5668\u3002
- \u9ad8\u6eab\u3001\u9ad8\u6fd5\u5ea6\uff1a\u512a\u5148\u8003\u616e\u51b7\u6c23\u6216\u51b7\u6c23\u9664\u6fd5\u6a21\u5f0f\u3002
- \u9ad8\u6eab\u3001\u4f4e\u6fd5\u5ea6\uff1a\u512a\u5148\u964d\u6eab\uff0c\u518d\u78ba\u8a8d\u662f\u5426\u9700\u8981\u52a0\u6fd5\u3002
- \u591a\u9805\u7570\u5e38\u6642\u8003\u616e\u8a2d\u5099\u4f7f\u7528\u9806\u5e8f\u3002
- \u74b0\u5883\u6b63\u5e38\u6642\u4e0d\u5efa\u8b70\u984d\u5916\u958b\u555f\u8a2d\u5099\u3002
- \u4e0d\u63a8\u6e2c\u7570\u5e38\u539f\u56e0\u3001\u4e0d\u5206\u6790\u6c23\u58d3\u3001\u4e0d\u634f\u9020\u8a2d\u5099\u6216\u611f\u6e2c\u8cc7\u8a0a\u3002
- \u8a2d\u5b9a\u503c\u61c9\u7b26\u5408\u4f7f\u7528\u8005\u8a2d\u5b9a\u7684\u6b63\u5e38\u74b0\u5883\u7bc4\u570d\u53ca\u8a2d\u5099\u5408\u7406\u4f7f\u7528\u689d\u4ef6\u3002
- \u5efa\u8b70\u904b\u8f49\u6642\u9593\u50c5\u70ba\u521d\u6b65\u4f30\u8a08\uff0c\u904b\u8f49\u5f8c\u5fc5\u9808\u91cd\u65b0\u78ba\u8a8d\u74b0\u5883\u6578\u64da\uff1b\u4e0d\u53ef\u4fdd\u8b49\u6307\u5b9a\u6642\u9593\u5167\u4e00\u5b9a\u6062\u5fa9\u6b63\u5e38\u3002
- \u4f7f\u7528\u7e41\u9ad4\u4e2d\u6587\u3002
\u53ea\u8f38\u51fa JSON object\uff0c\u4e14\u5fc5\u9808\u5305\u542b\u4ee5\u4e0b\u4e94\u500b\u5b57\u4e32\u6b04\u4f4d\uff0c\u4e0d\u8981\u4f7f\u7528 Markdown\uff1a
{"\u76ee\u524d\u74b0\u5883\u72c0\u614b":"...","\u5efa\u8b70\u958b\u555f\u7684\u8a2d\u5099":"...","\u5efa\u8b70\u8a2d\u5b9a\u503c":"...","\u5efa\u8b70\u904b\u8f49\u6642\u9593":"...","\u5f8c\u7e8c\u8655\u7406\u65b9\u5f0f":"..."}"""


class AdvisorError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 503) -> None:
        super().__init__(message)
        self.code = code
        self.http_status = http_status


def _now_local() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _save_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as output:
            temporary_path = output.name
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.unlink(temporary_path)


def _load_saved(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _content_to_sections(content: str) -> dict[str, str]:
    text = content.strip()
    if text.startswith("```"):
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AdvisorError("invalid_model_response", "Ollama \u56de\u61c9\u683c\u5f0f\u7121\u6cd5\u89e3\u6790\uff0c\u8acb\u91cd\u65b0\u7522\u751f\u5efa\u8b70\u3002", 502) from exc
    if not isinstance(parsed, dict):
        raise AdvisorError("invalid_model_response", "Ollama \u56de\u61c9\u4e0d\u662f\u6709\u6548\u7684 JSON \u7269\u4ef6\u3002", 502)
    sections = {key: str(parsed.get(key, "")).strip() for key in SECTION_KEYS}
    if not all(sections.values()):
        raise AdvisorError("invalid_model_response", "Ollama \u56de\u61c9\u7f3a\u5c11\u5fc5\u8981\u5efa\u8b70\u6b04\u4f4d\u3002", 502)
    return sections


class OllamaAdvisor:
    def __init__(self, base_url: str = OLLAMA_URL, model_name: str = MODEL_NAME,
                 saved_path: Path = LAST_RECOMMENDATION_PATH, timeout: int = TIMEOUT_SECONDS) -> None:
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self.saved_path = Path(saved_path)
        self.timeout = timeout

    def _request_json(self, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(self.base_url + path, data=data,
                          headers={"Content-Type": "application/json"} if data is not None else {},
                          method="POST" if data is not None else "GET")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            if exc.code == 404 and "model" in body.lower():
                raise AdvisorError("model_not_installed", f"Ollama \u5c1a\u672a\u5b89\u88dd\u6a21\u578b {self.model_name}\u3002", 503) from exc
            raise AdvisorError("ollama_http_error", f"Ollama API \u56de\u61c9 HTTP {exc.code}\u3002", 502) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise AdvisorError("ollama_unavailable", "\u7121\u6cd5\u9023\u7dda\u81f3 Ollama\uff0c\u8acb\u78ba\u8a8d Ollama \u5df2\u555f\u52d5\u3002", 503) from exc
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise AdvisorError("invalid_ollama_response", "Ollama \u56de\u61c9\u4e0d\u662f\u6709\u6548 JSON\u3002", 502) from exc
        if not isinstance(result, dict):
            raise AdvisorError("invalid_ollama_response", "Ollama \u56de\u61c9\u4e0d\u662f\u6709\u6548 JSON \u7269\u4ef6\u3002", 502)
        return result

    def _model_status(self) -> tuple[bool, list[str], str | None]:
        try:
            result = self._request_json("/api/tags")
        except AdvisorError as exc:
            return False, [], str(exc)
        names = [str(item.get("name", item.get("model", ""))) for item in result.get("models", [])
                 if isinstance(item, dict)]
        installed = any(name == self.model_name or name.startswith(self.model_name + "-") for name in names)
        return True, names, None if installed else f"\u6a21\u578b {self.model_name} \u5c1a\u672a\u5b89\u88dd\u3002"

    def status(self) -> dict[str, Any]:
        running, models, error = self._model_status()
        installed = any(name == self.model_name or name.startswith(self.model_name + "-") for name in models)
        return {"status": "ollama_unavailable" if not running else ("ready" if installed else "model_not_installed"),
                "ollama_running": running, "model_installed": installed, "model_name": self.model_name,
                "api_url": self.base_url + "/api/chat", "temperature": TEMPERATURE,
                "last_recommendation": _load_saved(self.saved_path), "error": error}

    @staticmethod
    def _normal_recommendation(snapshot: dict[str, Any]) -> dict[str, str]:
        values = snapshot["values"]
        return {
            "\u76ee\u524d\u74b0\u5883\u72c0\u614b": f"\u74b0\u5883\u6b63\u5e38\uff1a\u6eab\u5ea6 {values['temperature_c']:.2f}\u00b0C\uff0c\u76f8\u5c0d\u6fd5\u5ea6 {values['humidity_pct']:.2f}%RH\u3002",
            "\u5efa\u8b70\u958b\u555f\u7684\u8a2d\u5099": "\u4e0d\u9700\u8981\u984d\u5916\u958b\u555f\u8a2d\u5099\u3002",
            "\u5efa\u8b70\u8a2d\u5b9a\u503c": "\u7dad\u6301\u76ee\u524d\u8a2d\u5b9a\u3002",
            "\u5efa\u8b70\u904b\u8f49\u6642\u9593": "\u4e0d\u9700\u984d\u5916\u904b\u8f49\u3002",
            "\u5f8c\u7e8c\u8655\u7406\u65b9\u5f0f": "\u6301\u7e8c\u76e3\u770b\u611f\u6e2c\u6578\u64da\uff1b\u82e5\u74b0\u5883\u8b8a\u5316\uff0c\u91cd\u65b0\u78ba\u8a8d\u76ee\u524d\u72c0\u614b\u3002",
        }

    @staticmethod
    def _make_prompt(snapshot: dict[str, Any]) -> str:
        payload = {
            "device_id": snapshot["device_id"], "sensor_timestamp": snapshot["last_update"],
            "temperature_c": snapshot["values"]["temperature_c"],
            "humidity_pct": snapshot["values"]["humidity_pct"],
            "temperature_limits_c": {"low": snapshot["thresholds"]["temperature_low_c"],
                                     "high": snapshot["thresholds"]["temperature_high_c"]},
            "humidity_limits_pct": {"low": snapshot["thresholds"]["humidity_low_pct"],
                                    "high": snapshot["thresholds"]["humidity_high_pct"]},
            "threshold_detection_status": snapshot["status"],
            "instantaneous_violations": [item["label"] for item in snapshot["instantaneous_violations"]],
            "confirmed_anomaly_types": snapshot["active_event"]["anomaly_types"] if snapshot["active_event"] else [],
            "confirmation_count": snapshot["pending_count"],
            "normal_recovery_count": snapshot["normal_recovery_count"], "device_online": snapshot["device_online"],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def _chat(self, user_content: str) -> str:
        payload = {"model": self.model_name,
                   "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                                {"role": "user", "content": "\u8acb\u6839\u64da\u4ee5\u4e0b\u5373\u6642\u74b0\u5883\u8cc7\u6599\u63d0\u4f9b\u5efa\u8b70\uff1a\n" + user_content}],
                   "options": {"temperature": TEMPERATURE}, "stream": False, "think": False, "format": "json"}
        response = self._request_json("/api/chat", payload)
        message = response.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise AdvisorError("invalid_model_response", "Ollama \u6c92\u6709\u56de\u50b3\u5efa\u8b70\u5167\u5bb9\u3002", 502)
        return content

    def analyze(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        if not snapshot.get("device_online") or not snapshot.get("values") or not snapshot.get("last_update"):
            raise AdvisorError("device_offline", "\u8a2d\u5099\u96e2\u7dda\u6216\u6c92\u6709\u6709\u6548\u611f\u6e2c\u8cc7\u6599\uff0c\u7121\u6cd5\u7522\u751f\u5373\u6642\u5efa\u8b70\u3002", 409)
        if snapshot["status"] == "normal" and not snapshot.get("instantaneous_violations"):
            sections = self._normal_recommendation(snapshot)
            method = "Python \u6b63\u5e38\u74b0\u5883\u898f\u5247\uff08\u672a\u547c\u53eb Ollama\uff09"
        else:
            running, models, error = self._model_status()
            if not running:
                raise AdvisorError("ollama_unavailable", error or "Ollama \u5c1a\u672a\u555f\u52d5\u3002", 503)
            if not any(name == self.model_name or name.startswith(self.model_name + "-") for name in models):
                raise AdvisorError("model_not_installed", f"\u6a21\u578b {self.model_name} \u5c1a\u672a\u5b89\u88dd\u3002", 503)
            sections = _content_to_sections(self._chat(self._make_prompt(snapshot)))
            method = "Ollama qwen3:8b"
        result = {"analysis_time": _now_local(), "sensor_timestamp": snapshot["last_update"],
                  "device_id": snapshot["device_id"], "environment_status": snapshot["status"],
                  "model_name": self.model_name, "method": method, "sections": sections}
        try:
            _save_json(self.saved_path, result)
        except OSError as exc:
            raise AdvisorError("recommendation_save_failed", f"\u5efa\u8b70\u672a\u80fd\u5132\u5b58\uff1a{exc}", 500) from exc
        return result
