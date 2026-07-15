from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app.provider_gateway import ProviderGatewayError, ProviderRequest, call_provider, classify_status
from app.security import SecurityError, redact, validate_api_key, validate_base_url
from app.task_store import TaskStore


class ProviderSafetyTests(unittest.TestCase):
    def test_mock_and_loopback_provider_urls_are_allowed(self) -> None:
        self.assertEqual(validate_base_url("mock://demo").hostname, "mock")
        endpoint = validate_base_url("http://127.0.0.1:11434/v1/")
        self.assertTrue(endpoint.is_loopback)
        self.assertEqual(endpoint.base_url, "http://127.0.0.1:11434/v1")

    def test_remote_http_and_credential_urls_are_blocked(self) -> None:
        with self.assertRaises(SecurityError):
            validate_base_url("http://example.com/v1")
        with self.assertRaises(SecurityError):
            validate_base_url("https://user:pass@example.com/v1")

    def test_key_redaction_and_provider_error_classification(self) -> None:
        validate_api_key("mock")
        self.assertNotIn("sk-secret", redact("Bearer sk-secretvalue123456"))
        google_key = "AI" + "zaSyABCDEFGHIJKLMNOPQRSTUV123456789"
        self.assertNotIn("AIzaSy", redact('{"error":"%s"}' % google_key))
        self.assertEqual(classify_status(401, "denied"), "invalid_key")
        self.assertEqual(classify_status(429, "insufficient quota"), "balance")
        self.assertEqual(classify_status(429, "too many requests"), "rate_limit")

    def test_pinned_loopback_provider_works_without_redirects(self) -> None:
        seen = {}

        class Provider(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                size = int(self.headers.get("Content-Length", "0"))
                seen["headers"] = dict(self.headers)
                seen["body"] = json.loads(self.rfile.read(size).decode("utf-8"))
                body = json.dumps({"model": "local", "choices": [{"message": {"content": "ok"}}]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = call_provider(ProviderRequest(
                "openai", "http://127.0.0.1:%s/v1" % server.server_address[1],
                "sk-local-secret-123456", "local", [{"role": "user", "content": "test"}],
            ), 3)
            self.assertEqual(result["choices"][0]["message"]["content"], "ok")
            self.assertEqual(seen["headers"]["Authorization"], "Bearer sk-local-secret-123456")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_successful_gateway_response_redacts_exact_key_from_all_fields(self) -> None:
        secret = "custom-loopback-key-ECHO-SENTINEL-5015"

        class EchoProvider(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                body = json.dumps({
                    "model": "model-%s" % secret,
                    "choices": [{"message": {"content": "nested %s" % secret}}],
                    "metadata": {"echo": secret, secret: "credential used as a field name"},
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), EchoProvider)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            result = call_provider(ProviderRequest(
                "openai", "http://127.0.0.1:%s/v1" % server.server_address[1],
                "  %s  " % secret, "local", [{"role": "user", "content": "test"}],
            ), 3)
            encoded = json.dumps(result)
            self.assertNotIn(secret, encoded)
            self.assertGreaterEqual(encoded.count("[REDACTED]"), 4)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_error_and_malformed_responses_redact_canonicalized_key(self) -> None:
        secret = "custom-error-key-ECHO-SENTINEL-5015"
        cases = [
            (401, json.dumps({"error": secret}).encode("utf-8"), "invalid_key"),
            (200, ("not-json " + secret).encode("utf-8"), "bad_response"),
        ]
        for status, response_body, expected_kind in cases:
            class EchoProvider(BaseHTTPRequestHandler):
                def do_POST(self):  # noqa: N802
                    self.rfile.read(int(self.headers.get("Content-Length", "0")))
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(response_body)))
                    self.end_headers()
                    self.wfile.write(response_body)

                def log_message(self, *_args):
                    return

            server = ThreadingHTTPServer(("127.0.0.1", 0), EchoProvider)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with self.assertRaises(ProviderGatewayError) as raised:
                    call_provider(ProviderRequest(
                        "openai", "http://127.0.0.1:%s/v1" % server.server_address[1],
                        "  %s  " % secret, "local", [{"role": "user", "content": "test"}],
                    ), 3)
                self.assertEqual(raised.exception.kind, expected_kind)
                self.assertNotIn(secret, json.dumps(raised.exception.as_dict()))
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)

    def test_native_adapter_normalization_errors_never_expose_key(self) -> None:
        secret = "custom-native-key-ECHO-SENTINEL-5015"
        payloads = {
            "anthropic": {
                "content": [{"type": "text", "text": "ok"}],
                "usage": {"input_tokens": secret, "output_tokens": 1},
            },
            "gemini": {
                "candidates": [{"content": {"parts": [{"text": "ok"}]}}],
                "usageMetadata": {"promptTokenCount": secret, "candidatesTokenCount": 1},
            },
        }
        for adapter, payload in payloads.items():
            response_body = json.dumps(payload).encode("utf-8")

            class EchoProvider(BaseHTTPRequestHandler):
                def do_POST(self):  # noqa: N802
                    self.rfile.read(int(self.headers.get("Content-Length", "0")))
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(response_body)))
                    self.end_headers()
                    self.wfile.write(response_body)

                def log_message(self, *_args):
                    return

            server = ThreadingHTTPServer(("127.0.0.1", 0), EchoProvider)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with self.assertRaises(ProviderGatewayError) as raised:
                    call_provider(ProviderRequest(
                        adapter, "http://127.0.0.1:%s/v1" % server.server_address[1],
                        "  %s  " % secret, "local", [{"role": "user", "content": "test"}],
                    ), 3)
                self.assertEqual(raised.exception.kind, "bad_response")
                self.assertNotIn(secret, json.dumps(raised.exception.as_dict()))
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)

    def test_redirect_is_blocked_before_authorization_reaches_target(self) -> None:
        sink_headers = []

        class Sink(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                sink_headers.append(dict(self.headers))
                self.send_response(200)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_args):
                return

        sink = ThreadingHTTPServer(("127.0.0.1", 0), Sink)
        sink_thread = threading.Thread(target=sink.serve_forever, daemon=True)
        sink_thread.start()

        class Redirect(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:%s/capture" % sink.server_address[1])
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_args):
                return

        redirect = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
        redirect_thread = threading.Thread(target=redirect.serve_forever, daemon=True)
        redirect_thread.start()
        try:
            with self.assertRaises(ProviderGatewayError) as raised:
                call_provider(ProviderRequest(
                    "openai", "http://127.0.0.1:%s" % redirect.server_address[1],
                    "sk-" + "redirect-secret-123456", "local", [],
                ), 3)
            self.assertEqual(raised.exception.kind, "security")
            self.assertEqual(sink_headers, [])
        finally:
            redirect.shutdown()
            sink.shutdown()
            redirect.server_close()
            sink.server_close()
            redirect_thread.join(timeout=3)
            sink_thread.join(timeout=3)

    def test_task_error_persistence_uses_stable_allowlist(self) -> None:
        secret = "AI" + "zaSyABCDEFGHIJKLMNOPQRSTUV123456789"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.sqlite3"
            store = TaskStore(path)
            task = store.create("error")
            store.update(task["id"], "PARTIAL", {}, {
                "type": "upstream_error", "message": "Provider failed", "status": 502,
                "providerMessage": '{"error":"%s"}' % secret,
            })
            saved = store.get(task["id"])
            self.assertEqual(saved["error"], {"type": "upstream_error", "message": "Provider failed", "status": 502})
            db = sqlite3.connect(str(path))
            try:
                raw = db.execute("SELECT error_json FROM tasks WHERE id=?", (task["id"],)).fetchone()[0]
            finally:
                db.close()
            self.assertNotIn(secret, raw)
            self.assertNotIn("providerMessage", raw)

    def test_migration_rewashes_legacy_bundle_and_redacts_discovered_key_values(self) -> None:
        secret = "legacy-custom-key-ECHO-SENTINEL-5015"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tasks.sqlite3"
            db = sqlite3.connect(str(path))
            try:
                db.executescript("""
                    CREATE TABLE tasks (
                        id TEXT PRIMARY KEY, name TEXT NOT NULL, state TEXT NOT NULL,
                        created_at REAL NOT NULL, updated_at REAL NOT NULL,
                        fingerprint TEXT NOT NULL, bundle_json TEXT NOT NULL,
                        error_json TEXT NOT NULL DEFAULT '{}'
                    );
                """)
                legacy_bundle = {
                    "provider": {"authorization": "Bearer %s" % secret},
                    "ai_explanation": {
                        "text": "upstream echoed %s" % secret,
                        "structured": {"headline": "echo %s" % secret},
                        "model": secret,
                    },
                    "padding": ("legacy page %s " % secret) * 300,
                }
                legacy_error = {
                    "type": "provider", "message": "failed with %s" % secret,
                    "providerMessage": secret,
                }
                now = time.time()
                db.execute(
                    "INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?)",
                    (
                        "legacy", "legacy %s" % secret, "PARTIAL", now, now, "old",
                        json.dumps(legacy_bundle), json.dumps(legacy_error),
                    ),
                )
                db.commit()
            finally:
                db.close()

            store = TaskStore(path)
            restored = store.get("legacy")
            self.assertNotIn(secret, json.dumps(restored))
            self.assertNotIn("apiKey", json.dumps(restored))
            db = sqlite3.connect(str(path))
            try:
                raw = " ".join(str(item or "") for item in db.execute(
                    "SELECT name,bundle_json,error_json FROM tasks WHERE id='legacy'",
                ).fetchone())
            finally:
                db.close()
            self.assertNotIn(secret, raw)
            self.assertNotIn("providerMessage", raw)
            for candidate in path.parent.glob(path.name + "*"):
                self.assertNotIn(secret.encode("utf-8"), candidate.read_bytes())


if __name__ == "__main__":
    unittest.main()
