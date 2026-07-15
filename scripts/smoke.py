"""End-to-end local smoke test for the HTTP, analysis, export, and mock-AI path."""

from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.http_app import build_server  # noqa: E402
from app.task_store import TaskStore  # noqa: E402


CSRF = {}


def call(port: int, method: str, path: str, payload=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    if method in {"POST", "PUT", "DELETE"}:
        if port not in CSRF:
            CSRF[port] = call(port, "GET", "/api/session")["csrfToken"]
        headers["X-StabilityGrid-CSRF"] = CSRF[port]
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    data = json.loads(response.read().decode("utf-8"))
    connection.close()
    if response.status >= 400:
        raise RuntimeError("%s %s -> %s %s" % (method, path, response.status, data))
    return data


def main() -> int:
    with tempfile.TemporaryDirectory() as directory:
        store = TaskStore(Path(directory) / "smoke.sqlite3")
        server = build_server("127.0.0.1", 0, store)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            health = call(port, "GET", "/api/health")
            fixture = call(port, "GET", "/api/fixtures/resilient_diversified_core")
            task = call(port, "POST", "/api/tasks", {"name": "Smoke field"})
            analysis = call(port, "POST", "/api/analyze", {
                "taskId": task["id"],
                "sourceName": "Smoke field",
                "institutionsCsv": fixture["institutionsCsv"],
                "exposuresCsv": fixture["exposuresCsv"],
                "scenario": fixture["scenario"],
                "scenarioOverrides": {"severity": 1.1},
            })
            exported = call(port, "POST", "/api/export", {"analysis": analysis})
            job = call(port, "POST", "/api/ai/jobs", {
                "taskId": task["id"],
                "analysis": analysis,
                "qualitativeNotes": ["Smoke test note; not calculated evidence."],
                "provider": {"adapter": "openai", "baseUrl": "mock://stabilitygrid", "apiKey": "mock", "model": "stabilitygrid-mock"},
            })
            deadline = time.time() + 5
            while time.time() < deadline:
                job = call(port, "GET", "/api/ai/jobs/%s" % job["id"])
                if job["state"] in {"COMPLETE", "FAILED", "CANCELLED"}:
                    break
                time.sleep(0.04)
            if job["state"] != "COMPLETE":
                raise RuntimeError("mock AI job did not complete: %s" % job)
            if "# StabilityGrid" not in exported["markdown"]:
                raise RuntimeError("export markdown missing expected heading")
            saved = call(port, "GET", "/api/tasks/%s" % task["id"])
            if saved["state"] != "COMPLETE" or "apiKey" in json.dumps(saved):
                raise RuntimeError("history checkpoint failed credential/state invariant")
            print("SMOKE OK")
            print("  health fixtures: %s" % health["fixture_count"])
            print("  institutions:    %s" % analysis["imported"]["quality"]["institution_count"])
            print("  defaults:        %s" % analysis["result"]["system"]["default_count"])
            print("  reverse break:   %s" % analysis["reverse_stress"]["threshold_severity"])
            print("  mock tokens:     %s" % job["usage"]["total_tokens"])
            print("  saved state:     %s" % saved["state"])
            return 0
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    raise SystemExit(main())
