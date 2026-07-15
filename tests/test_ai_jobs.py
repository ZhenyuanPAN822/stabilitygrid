from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from app.ai_jobs import AIJobManager, normalize_explanation, preview_ai_evidence
from app.task_store import TaskStore
from domain.engine import run_analysis
from domain.ingest import parse_bundle
from tests._helpers import fixture


class AIJobBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        source = fixture("resilient_diversified_core")
        imported = parse_bundle(source["institutionsCsv"], source["exposuresCsv"], source["scenario"])
        cls.analysis = run_analysis(imported)

    def test_preview_is_allowlisted_and_fingerprinted(self) -> None:
        analysis = json.loads(json.dumps(self.analysis))
        analysis["imported"]["institutions"][0]["notes"] = "RAW_IMPORT_NOTE_SECRET"
        preview = preview_ai_evidence(analysis, ["Operator note"])
        encoded = json.dumps(preview["evidence"])
        self.assertEqual(len(preview["fingerprint"]), 64)
        self.assertEqual(preview["evidence"]["schema_version"], 2)
        self.assertNotIn("RAW_IMPORT_NOTE_SECRET", encoded)
        self.assertNotIn('"lender_id"', encoded)
        self.assertNotIn('"edges"', encoded)
        self.assertEqual(preview["evidence"]["qualitative_notes"], ["Operator note"])

    def test_preview_reduces_raw_quality_warnings_to_safe_counts(self) -> None:
        analysis = json.loads(json.dumps(self.analysis))
        raw_warning = "duplicate PRIVATE_LENDER -> PRIVATE_BORROWER instrument rows are treated as separate claims"
        analysis["imported"]["quality"]["warnings"] = [raw_warning]
        analysis["decision_record"]["data_warnings"] = [raw_warning]
        preview = preview_ai_evidence(analysis, [])
        encoded = json.dumps(preview["evidence"])
        self.assertNotIn("PRIVATE_LENDER", encoded)
        self.assertNotIn("PRIVATE_BORROWER", encoded)
        self.assertNotIn("->", encoded)
        self.assertEqual(preview["evidence"]["data_quality"]["warning_count"], 1)
        self.assertEqual(
            preview["evidence"]["data_quality"]["warning_categories"],
            [{"category": "duplicate_exposure_rows", "count": 1}],
        )
        self.assertEqual(preview["evidence"]["decision_record"]["warning_count"], 1)

    def test_provider_json_is_normalized_to_a_safe_render_schema(self) -> None:
        normalized = normalize_explanation(json.dumps({
            "headline": ["unexpected", "shape"],
            "system_readout": "single item",
            "critical_nodes": {"id": "NODE"},
            "challenge_questions": ["one", {"two": 2}],
            "unknown_html": "<img src=x onerror=alert(1)>",
        }))
        self.assertIsInstance(normalized, dict)
        self.assertIsInstance(normalized["system_readout"], list)
        self.assertIsInstance(normalized["critical_nodes"], list)
        self.assertNotIn("unknown_html", normalized)
        self.assertTrue(all(isinstance(item, str) for item in normalized["challenge_questions"]))
        self.assertIsNone(normalize_explanation("plain text is not the response schema"))
        fenced = normalize_explanation("```json\n{\"headline\":\"bounded\"}\n```")
        self.assertEqual(fenced["headline"], "bounded")

    def test_cancel_wins_atomically_before_result_commit(self) -> None:
        class GatedManager(AIJobManager):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.at_commit = threading.Event()
                self.release_commit = threading.Event()

            def _commit_complete(self, job_id, result, usage, qualitative, secrets=()):
                self.at_commit.set()
                self.release_commit.wait(3)
                return super()._commit_complete(job_id, result, usage, qualitative, secrets)

        with tempfile.TemporaryDirectory() as directory:
            store = TaskStore(Path(directory) / "tasks.sqlite3")
            task = store.create("cancel race", {"analysis": self.analysis})
            store.update(task["id"], "ANALYSIS_COMPLETE", {"analysis": self.analysis})
            manager = GatedManager(store)
            job = manager.create(
                {"adapter": "openai", "baseUrl": "mock://stabilitygrid", "apiKey": "mock", "model": "mock"},
                self.analysis, [], task["id"],
            )
            self.assertTrue(manager.at_commit.wait(5))
            self.assertTrue(manager.cancel(job["id"]))
            manager.release_commit.set()
            deadline = time.time() + 2
            while time.time() < deadline and manager.get(job["id"])["state"] != "CANCELLED":
                time.sleep(0.01)
            final_job = manager.get(job["id"])
            final_task = store.get(task["id"])
            self.assertEqual(final_job["state"], "CANCELLED")
            self.assertEqual(final_task["state"], "CANCELLED")
            self.assertNotIn("ai_explanation", final_task["bundle"])

    def test_successful_provider_key_echo_is_recursively_redacted_before_history(self) -> None:
        secret = "custom-provider-key-ECHO-SENTINEL-5015"
        provider_content = json.dumps({
            "headline": "Provider echoed %s" % secret,
            "system_readout": ["nested %s" % secret],
            "boundary": "bounded",
        })

        def echoed(_request, _timeout):
            return {
                "model": "provider-model-%s" % secret,
                "choices": [{"message": {"content": provider_content}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.sqlite3"
            store = TaskStore(path)
            task = store.create("provider echo", {"analysis": self.analysis})
            store.update(task["id"], "ANALYSIS_COMPLETE", {"analysis": self.analysis})
            manager = AIJobManager(store)
            preview = manager.preview(self.analysis, [], task["id"])
            with patch("app.ai_jobs.call_provider", side_effect=echoed):
                job = manager.create(
                    {
                        "adapter": "openai", "baseUrl": "https://provider.example/v1",
                        "apiKey": "  %s  " % secret, "model": "provider-model",
                    },
                    self.analysis, [], task["id"], True, preview["fingerprint"],
                )
                deadline = time.time() + 5
                while time.time() < deadline:
                    job = manager.get(job["id"])
                    if job["state"] in {"COMPLETE", "FAILED", "CANCELLED"}:
                        break
                    time.sleep(0.01)
            self.assertEqual(job["state"], "COMPLETE")
            self.assertNotIn(secret, json.dumps(job))
            self.assertIn("[REDACTED]", json.dumps(job))
            saved = store.get(task["id"])
            self.assertNotIn(secret, json.dumps(saved))
            db = sqlite3.connect(str(path))
            try:
                raw = " ".join(str(item or "") for item in db.execute(
                    "SELECT name,bundle_json,error_json FROM tasks WHERE id=?", (task["id"],),
                ).fetchone())
            finally:
                db.close()
            self.assertNotIn(secret, raw)


if __name__ == "__main__":
    unittest.main()
