from __future__ import annotations

import gc
import http.client
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from app.http_app import build_server
from app.task_store import TaskStore
from tests._helpers import fixture


class HttpFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        store = TaskStore(Path(self.tempdir.name) / "tasks.sqlite3")
        self.server = build_server("127.0.0.1", 0, store)
        self.port = self.server.server_address[1]
        self.csrf = ""
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        status, session = self.request("GET", "/api/session")
        self.assertEqual(status, 200)
        self.csrf = session["csrfToken"]

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        setattr(self.server, "task_store", None)
        setattr(self.server, "ai_jobs", None)
        self.server = None
        gc.collect()
        self.tempdir.cleanup()

    def request(self, method: str, path: str, payload=None, extra_headers=None, include_csrf: bool = True, return_headers: bool = False):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if payload is not None else {}
        if include_csrf and method in {"POST", "PUT", "DELETE"} and self.csrf:
            headers["X-StabilityGrid-CSRF"] = self.csrf
        headers.update(extra_headers or {})
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        status = response.status
        response_headers = {name.lower(): value for name, value in response.getheaders()}
        data = json.loads(response.read().decode("utf-8"))
        connection.close()
        if return_headers:
            return status, data, response_headers
        return status, data

    def test_end_to_end_analysis_export_mock_ai_history_and_resume_payload(self) -> None:
        status, health = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["fixture_count"], 5)

        status, task = self.request("POST", "/api/tasks", {"name": "Regional run", "bundle": {"apiKey": "must-never-persist"}})
        self.assertEqual(status, 201)
        self.assertNotIn("apiKey", task["bundle"])
        source = fixture("regional_bank_web")
        status, analysis = self.request("POST", "/api/analyze", {
            "taskId": task["id"], "sourceName": "Regional web",
            "institutionsCsv": source["institutionsCsv"], "exposuresCsv": source["exposuresCsv"],
            "scenario": source["scenario"], "scenarioOverrides": {"severity": 0.85},
        })
        self.assertEqual(status, 200)
        self.assertIn("reverse_stress", analysis)
        self.assertIn("system_action_plan", analysis)

        status, exported = self.request("POST", "/api/export", {"analysis": analysis})
        self.assertEqual(status, 200)
        self.assertIn("# StabilityGrid System Action Plan", exported["markdown"])

        status, tested = self.request("POST", "/api/provider/test", {"provider": {"adapter": "openai", "baseUrl": "mock://stabilitygrid", "apiKey": "mock", "model": "stabilitygrid-mock"}})
        self.assertEqual(status, 200)
        self.assertTrue(tested["mock"])

        status, job = self.request("POST", "/api/ai/jobs", {
            "taskId": task["id"], "analysis": analysis,
            "qualitativeNotes": ["Exposure file excludes derivatives replacement cost."],
            "provider": {"adapter": "openai", "baseUrl": "mock://stabilitygrid", "apiKey": "mock", "model": "stabilitygrid-mock"},
        })
        self.assertEqual(status, 202)
        deadline = time.time() + 5
        while time.time() < deadline:
            _, job = self.request("GET", "/api/ai/jobs/%s" % job["id"])
            if job["state"] in {"COMPLETE", "FAILED"}:
                break
            time.sleep(0.03)
        self.assertEqual(job["state"], "COMPLETE")
        self.assertGreater(job["usage"]["total_tokens"], 0)
        self.assertIn("headline", job["result"]["structured"])

        status, saved = self.request("GET", "/api/tasks/%s" % task["id"])
        self.assertEqual(status, 200)
        self.assertEqual(saved["state"], "COMPLETE")
        self.assertIn("source_inputs", saved["bundle"])
        self.assertIn("ai_explanation", saved["bundle"])
        self.assertNotIn("apiKey", json.dumps(saved))

    def test_bad_network_input_and_ai_cancel_return_explicit_states(self) -> None:
        status, error = self.request("POST", "/api/analyze", {"institutionsCsv": "", "exposuresCsv": "", "scenario": {}})
        self.assertEqual(status, 422)
        self.assertEqual(error["error"]["type"], "analysis")
        source = fixture("resilient_diversified_core")
        status, analysis = self.request("POST", "/api/analyze", {**source})
        self.assertEqual(status, 200)
        status, job = self.request("POST", "/api/ai/jobs", {
            "analysis": analysis, "provider": {"baseUrl": "mock://stabilitygrid", "apiKey": "mock", "model": "mock", "adapter": "openai"},
        })
        self.assertEqual(status, 202)
        status, cancelled = self.request("DELETE", "/api/ai/jobs/%s" % job["id"])
        self.assertEqual(status, 200)
        self.assertTrue(cancelled["ok"])
        _, final = self.request("GET", "/api/ai/jobs/%s" % job["id"])
        self.assertEqual(final["state"], "CANCELLED")

    def test_localhost_host_origin_content_type_and_csrf_guards(self) -> None:
        status, error, response_headers = self.request(
            "GET", "/api/tasks", extra_headers={"Host": "attacker.example:%s" % self.port}, return_headers=True,
        )
        self.assertEqual(status, 421)
        self.assertEqual(error["error"]["type"], "host")
        self.assertEqual(response_headers.get("connection"), "close")

        status, error = self.request("POST", "/api/tasks", {"name": "missing csrf"}, include_csrf=False)
        self.assertEqual(status, 403)
        self.assertEqual(error["error"]["type"], "csrf")

        status, error = self.request(
            "POST", "/api/tasks", {"name": "wrong type"}, extra_headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(status, 415)
        self.assertEqual(error["error"]["type"], "content_type")

        status, error = self.request(
            "POST", "/api/tasks", {"name": "cross site"},
            extra_headers={"Origin": "https://attacker.example", "Sec-Fetch-Site": "cross-site"},
        )
        self.assertEqual(status, 403)
        self.assertEqual(error["error"]["type"], "origin")

        status, task = self.request(
            "POST", "/api/tasks", {"name": "same origin"},
            extra_headers={"Origin": "http://127.0.0.1:%s" % self.port, "Sec-Fetch-Site": "same-origin"},
        )
        self.assertEqual(status, 201)
        self.assertEqual(task["name"], "same origin")

    def test_ai_preview_excludes_raw_inputs_and_network_provider_requires_exact_consent(self) -> None:
        source = fixture("resilient_diversified_core")
        status, analysis = self.request("POST", "/api/analyze", {**source})
        self.assertEqual(status, 200)
        analysis["imported"]["institutions"][0]["notes"] = "RAW_NOTE_SECRET_SHOULD_NOT_LEAVE"
        status, preview = self.request("POST", "/api/ai/preview", {
            "analysis": analysis, "qualitativeNotes": ["Operator note"],
        })
        self.assertEqual(status, 200)
        encoded = json.dumps(preview["evidence"])
        self.assertNotIn("RAW_NOTE_SECRET_SHOULD_NOT_LEAVE", encoded)
        self.assertNotIn('"lender_id"', encoded)
        self.assertNotIn('"edges"', encoded)
        self.assertEqual(len(preview["fingerprint"]), 64)
        self.assertTrue(preview["evidence"]["boundary"]["deterministic_fields_locked"])

        provider = {"adapter": "openai", "baseUrl": "https://api.openai.com/v1", "apiKey": "sk-" + "test-not-sent-123456", "model": "test"}
        status, error = self.request("POST", "/api/ai/jobs", {
            "analysis": analysis, "provider": provider, "qualitativeNotes": ["Operator note"],
        })
        self.assertEqual(status, 400)
        self.assertIn("consent", error["error"]["message"])
        status, error = self.request("POST", "/api/ai/jobs", {
            "analysis": analysis, "provider": provider, "qualitativeNotes": ["Operator note"],
            "consent": True, "evidenceFingerprint": "stale",
        })
        self.assertEqual(status, 400)
        self.assertIn("stale", error["error"]["message"])


if __name__ == "__main__":
    unittest.main()
