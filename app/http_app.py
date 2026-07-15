"""Static web server, deterministic stress API, history, and BYOK proxy."""

from __future__ import annotations

import ipaddress
import json
import mimetypes
import os
import posixpath
import re
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlsplit

from domain.actions import export_markdown
from domain.engine import run_analysis
from domain.ingest import parse_bundle

from .ai_jobs import AIJobManager, test_config
from .provider_gateway import ProviderGatewayError
from .task_store import TaskStore


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
FIXTURES = ROOT / "fixtures"
MAX_BODY_BYTES = 8 * 1024 * 1024
DEFAULT_TIMEOUT = float(os.environ.get("STABILITYGRID_PROVIDER_TIMEOUT", "120"))
SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,80}$")


def fixture_catalog() -> Any:
    items = []
    if not FIXTURES.exists():
        return items
    for directory in sorted(FIXTURES.iterdir()):
        if not directory.is_dir() or not SLUG.match(directory.name):
            continue
        required = [directory / "institutions.csv", directory / "exposures.csv", directory / "scenario.json"]
        if not all(item.is_file() for item in required):
            continue
        try:
            scenario = json.loads(required[2].read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        items.append({
            "id": directory.name,
            "name": scenario.get("name", directory.name.replace("_", " ").title()),
            "description": scenario.get("description", ""),
            "currency": scenario.get("currency", "USD mn"),
        })
    return items


def load_fixture(slug: str) -> Dict[str, Any]:
    if not SLUG.match(slug):
        raise ValueError("invalid fixture id")
    directory = (FIXTURES / slug).resolve()
    try:
        directory.relative_to(FIXTURES.resolve())
    except ValueError as exc:
        raise ValueError("invalid fixture path") from exc
    if not directory.is_dir():
        raise FileNotFoundError("fixture not found")
    institutions = (directory / "institutions.csv").read_text(encoding="utf-8")
    exposures = (directory / "exposures.csv").read_text(encoding="utf-8")
    scenario_text = (directory / "scenario.json").read_text(encoding="utf-8")
    scenario = json.loads(scenario_text)
    return {"id": slug, "institutionsCsv": institutions, "exposuresCsv": exposures, "scenario": scenario}


class StabilityGridHandler(BaseHTTPRequestHandler):
    server_version = "StabilityGrid/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        # Request paths only; never bodies or authorization-bearing headers.
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))

    def _headers(self, content_type: str, length: int, cache: str = "no-store") -> None:
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        if self.close_connection:
            self.send_header("Connection", "close")
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")

    def _reject_guard(self, error_type: str, message: str, status: int) -> bool:
        # A rejected request body remains unread.  Close the connection after
        # the response so those bytes cannot be parsed as a pipelined request.
        self.close_connection = True
        self._json({"error": {"type": error_type, "message": message}}, status)
        return False

    def _guard(self, mutating: bool = False, require_json: bool = False) -> bool:
        raw_host = str(self.headers.get("Host") or "").strip()
        try:
            authority = urlsplit("//" + raw_host)
            hostname = str(authority.hostname or "").rstrip(".").lower()
            request_port = authority.port
        except ValueError:
            hostname = ""
            request_port = None
        allowed_hosts = getattr(self.server, "allowed_hosts", set())
        server_port = int(self.server.server_address[1])
        loopback_only = bool(getattr(self.server, "loopback_only", False))
        if not hostname or hostname not in allowed_hosts or (loopback_only and request_port not in {server_port, None if server_port == 80 else -1}):
            return self._reject_guard("host", "request Host is not allowed", 421)
        if not mutating:
            return True
        origin = str(self.headers.get("Origin") or "").strip().rstrip("/")
        fetch_site = str(self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        if fetch_site == "cross-site" or (origin and origin not in getattr(self.server, "allowed_origins", set())):
            return self._reject_guard("origin", "cross-origin mutation is not allowed", 403)
        supplied = str(self.headers.get("X-StabilityGrid-CSRF") or "")
        expected = str(getattr(self.server, "csrf_token", ""))
        if not supplied or not secrets.compare_digest(supplied, expected):
            return self._reject_guard("csrf", "missing or invalid CSRF token", 403)
        if require_json:
            content_type = str(self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                return self._reject_guard("content_type", "application/json is required", 415)
        return True

    def _json(self, payload: Any, status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self._headers("application/json; charset=utf-8", len(data))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _bytes(self, payload: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self._headers(content_type, len(payload), "public, max-age=60")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _payload(self) -> Dict[str, Any]:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise ValueError("invalid content length") from exc
        if length <= 0:
            return {}
        if length > MAX_BODY_BYTES:
            raise OverflowError("request body too large")
        value = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("JSON body must be an object")
        return value

    def _store(self) -> TaskStore:
        return getattr(self.server, "task_store")

    def _jobs(self) -> AIJobManager:
        return getattr(self.server, "ai_jobs")

    def do_GET(self) -> None:  # noqa: N802
        if not self._guard():
            return
        parts = urlsplit(self.path)
        path = parts.path
        if path == "/api/session":
            return self._json({
                "csrfToken": str(getattr(self.server, "csrf_token", "")),
                "boundary": "same-origin localhost session",
            })
        if path in {"/api/health", "/healthz"}:
            return self._json({"ok": True, "product": "stabilitygrid", "python_stdlib": True, "fixture_count": len(fixture_catalog())})
        if path == "/api/fixtures":
            return self._json({"fixtures": fixture_catalog()})
        if path.startswith("/api/fixtures/"):
            slug = path.rsplit("/", 1)[-1]
            try:
                return self._json(load_fixture(slug))
            except FileNotFoundError:
                return self._json({"error": {"type": "not_found", "message": "fixture not found"}}, 404)
            except (ValueError, OSError, json.JSONDecodeError) as exc:
                return self._json({"error": {"type": "fixture", "message": str(exc)}}, 400)
        if path == "/api/tasks":
            try:
                limit = int((parse_qs(parts.query).get("limit") or ["50"])[0])
            except ValueError:
                return self._json({"error": {"type": "bad_request", "message": "task limit must be an integer"}}, 400)
            return self._json({"tasks": self._store().list(limit)})
        if path.startswith("/api/tasks/"):
            task = self._store().get(path.rsplit("/", 1)[-1])
            return self._json(task) if task else self._json({"error": {"type": "not_found", "message": "task not found"}}, 404)
        if path == "/api/ai/jobs":
            return self._json({"jobs": self._jobs().list()})
        if path.startswith("/api/ai/jobs/"):
            job = self._jobs().get(path.rsplit("/", 1)[-1])
            return self._json(job) if job else self._json({"error": {"type": "not_found", "message": "AI job not found"}}, 404)
        return self._serve_static(path)

    def do_HEAD(self) -> None:  # noqa: N802
        if not self._guard():
            return
        return self._serve_static(urlsplit(self.path).path)

    def do_POST(self) -> None:  # noqa: N802
        if not self._guard(mutating=True, require_json=True):
            return
        try:
            payload = self._payload()
        except OverflowError as exc:
            return self._json({"error": {"type": "bad_request", "message": str(exc)}}, 413)
        except (UnicodeDecodeError, ValueError, json.JSONDecodeError):
            return self._json({"error": {"type": "bad_request", "message": "invalid JSON body"}}, 400)
        path = urlsplit(self.path).path
        if path == "/api/tasks":
            return self._json(self._store().create(str(payload.get("name") or "Untitled system stress"), payload.get("bundle") if isinstance(payload.get("bundle"), dict) else {}), 201)
        if path == "/api/analyze":
            return self._analyze(payload)
        if path == "/api/export":
            analysis = payload.get("analysis")
            if not isinstance(analysis, dict) or not isinstance(analysis.get("result"), dict):
                return self._json({"error": {"type": "export", "message": "completed analysis is required"}}, 400)
            markdown = export_markdown(analysis)
            record_id = str((analysis.get("decision_record") or {}).get("record_id") or "stabilitygrid")
            return self._json({"filename": record_id.lower() + "-action-plan.md", "markdown": markdown, "decision_record": analysis.get("decision_record", {}), "analysis": analysis})
        if path == "/api/provider/test":
            config = payload.get("provider") if isinstance(payload.get("provider"), dict) else payload
            try:
                return self._json(test_config(config, min(DEFAULT_TIMEOUT, 30.0), bool(os.environ.get("STABILITYGRID_MOCK"))))
            except ProviderGatewayError as exc:
                return self._json({"error": exc.as_dict()}, exc.status if 400 <= exc.status < 600 else 502)
            except (ValueError, TypeError) as exc:
                return self._json({"error": {"type": "provider", "message": str(exc)}}, 400)
        if path == "/api/ai/preview":
            try:
                preview = self._jobs().preview(
                    payload.get("analysis"), payload.get("qualitativeNotes", []), str(payload.get("taskId") or ""),
                )
                return self._json(preview)
            except ValueError as exc:
                return self._json({"error": {"type": "ai_preview", "message": str(exc)}}, 400)
        if path == "/api/ai/jobs":
            provider = payload.get("provider") if isinstance(payload.get("provider"), dict) else {}
            try:
                job = self._jobs().create(
                    provider, payload.get("analysis"), payload.get("qualitativeNotes", []),
                    str(payload.get("taskId") or ""), bool(payload.get("consent")),
                    str(payload.get("evidenceFingerprint") or ""),
                )
                return self._json(job, 202)
            except ValueError as exc:
                return self._json({"error": {"type": "ai_job", "message": str(exc)}}, 400)
        return self._json({"error": {"type": "not_found", "message": "unknown endpoint"}}, 404)

    def do_PUT(self) -> None:  # noqa: N802
        if not self._guard(mutating=True, require_json=True):
            return
        try:
            payload = self._payload()
        except (OverflowError, UnicodeDecodeError, ValueError, json.JSONDecodeError):
            return self._json({"error": {"type": "bad_request", "message": "invalid JSON body"}}, 400)
        path = urlsplit(self.path).path
        if not path.startswith("/api/tasks/"):
            return self._json({"error": {"type": "not_found", "message": "unknown endpoint"}}, 404)
        task_id = path.rsplit("/", 1)[-1]
        try:
            task = self._store().update(
                task_id, str(payload.get("state")) if payload.get("state") else None,
                payload.get("bundle") if isinstance(payload.get("bundle"), dict) else None,
                payload.get("error") if isinstance(payload.get("error"), dict) else None,
                str(payload.get("name")) if payload.get("name") else None,
            )
        except ValueError as exc:
            return self._json({"error": {"type": "bad_request", "message": str(exc)}}, 400)
        return self._json(task) if task else self._json({"error": {"type": "not_found", "message": "task not found"}}, 404)

    def do_DELETE(self) -> None:  # noqa: N802
        if not self._guard(mutating=True, require_json=False):
            return
        path = urlsplit(self.path).path
        if path.startswith("/api/tasks/"):
            ok = self._store().delete(path.rsplit("/", 1)[-1])
            return self._json({"ok": ok}, 200 if ok else 404)
        if path.startswith("/api/ai/jobs/"):
            ok = self._jobs().cancel(path.rsplit("/", 1)[-1])
            return self._json({"ok": ok}, 200 if ok else 404)
        return self._json({"error": {"type": "not_found", "message": "unknown endpoint"}}, 404)

    def do_OPTIONS(self) -> None:  # noqa: N802
        if not self._guard():
            return
        return self._json({"error": {"type": "origin", "message": "cross-origin requests are not supported"}}, 403)

    def _analyze(self, payload: Dict[str, Any]) -> None:
        task_id = str(payload.get("taskId") or "")
        task = self._store().get(task_id) if task_id else None
        if task:
            self._store().update(task_id, "RUNNING", task.get("bundle", {}))
        try:
            imported = parse_bundle(
                str(payload.get("institutionsCsv") or ""),
                str(payload.get("exposuresCsv") or ""),
                payload.get("scenario") if payload.get("scenario") is not None else {},
            )
            overrides = payload.get("scenarioOverrides") if isinstance(payload.get("scenarioOverrides"), dict) else {}
            analysis = run_analysis(imported, overrides)
        except (ValueError, TypeError, KeyError) as exc:
            error = {"type": "analysis", "message": str(exc)}
            if task:
                self._store().update(task_id, "FAILED", task.get("bundle", {}), error)
            return self._json({"error": error}, 422)
        if task:
            self._store().update(task_id, "ANALYSIS_COMPLETE", {
                "analysis": analysis,
                "source_name": str(payload.get("sourceName") or "Uploaded system"),
                "source_inputs": {
                    "institutionsCsv": str(payload.get("institutionsCsv") or ""),
                    "exposuresCsv": str(payload.get("exposuresCsv") or ""),
                    "scenario": payload.get("scenario") if payload.get("scenario") is not None else {},
                },
            })
        return self._json(analysis)

    def _serve_static(self, url_path: str) -> None:
        relative = "/index.html" if url_path in {"", "/"} else url_path
        relative = posixpath.normpath(relative).lstrip("/")
        candidate = (WEB / Path(*relative.split("/"))).resolve()
        try:
            candidate.relative_to(WEB.resolve())
        except ValueError:
            return self._json({"error": {"type": "forbidden", "message": "path traversal blocked"}}, 403)
        if candidate.is_dir():
            candidate = candidate / "index.html"
        if not candidate.is_file():
            return self._json({"error": {"type": "not_found", "message": "file not found"}}, 404)
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or candidate.suffix in {".js", ".json", ".svg"}:
            content_type += "; charset=utf-8"
        return self._bytes(candidate.read_bytes(), content_type)


def build_server(host: str = "127.0.0.1", port: int = 8000, task_store: Optional[TaskStore] = None) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer((host, port), StabilityGridHandler)
    server.daemon_threads = True
    store = task_store or TaskStore()
    normalized_host = str(host or "").rstrip(".").lower()
    try:
        loopback_only = ipaddress.ip_address(normalized_host).is_loopback
    except ValueError:
        loopback_only = normalized_host == "localhost"
    configured_hosts = {
        item.strip().rstrip(".").lower()
        for item in os.environ.get("STABILITYGRID_ALLOWED_HOSTS", "").split(",") if item.strip()
    }
    allowed_hosts = set(configured_hosts)
    if loopback_only:
        allowed_hosts.update({"127.0.0.1", "localhost", "::1"})
    elif normalized_host not in {"", "0.0.0.0", "::"}:
        allowed_hosts.add(normalized_host)
    actual_port = int(server.server_address[1])
    allowed_origins = {
        item.strip().rstrip("/")
        for item in os.environ.get("STABILITYGRID_ALLOWED_ORIGINS", "").split(",") if item.strip()
    }
    for allowed in allowed_hosts:
        display = "[%s]" % allowed if ":" in allowed else allowed
        allowed_origins.add("http://%s:%d" % (display, actual_port))
    setattr(server, "loopback_only", loopback_only)
    setattr(server, "allowed_hosts", allowed_hosts)
    setattr(server, "allowed_origins", allowed_origins)
    setattr(server, "csrf_token", secrets.token_urlsafe(32))
    setattr(server, "task_store", store)
    setattr(server, "ai_jobs", AIJobManager(store, DEFAULT_TIMEOUT, bool(os.environ.get("STABILITYGRID_MOCK"))))
    return server
