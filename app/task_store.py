"""Durable, credential-free analysis history backed by SQLite."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .security import redact, redact_text, redact_tree


STATES = {"DRAFT", "RUNNING", "ANALYSIS_COMPLETE", "AI_QUEUED", "AI_RUNNING", "COMPLETE", "PARTIAL", "FAILED", "CANCELLED"}
CREDENTIAL_FIELDS = {
    "apikey", "authorization", "xapikey", "key", "secret", "token",
    "password", "passwd", "credential", "credentials", "accesstoken",
    "refreshtoken", "clientsecret", "bearer",
}


class TaskStore:
    def __init__(self, path: Optional[Any] = None) -> None:
        data_dir = Path(os.environ.get("STABILITYGRID_DATA_DIR") or Path.home() / ".stabilitygrid")
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = Path(path) if path else data_dir / "tasks.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._migrate()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(str(self.path), timeout=10)
        connection.row_factory = sqlite3.Row
        # Ensure UPDATE/DELETE operations overwrite removed cell content rather
        # than leaving credentials recoverable on SQLite freelist pages.
        connection.execute("PRAGMA secure_delete=ON")
        return connection

    def _migrate(self) -> None:
        rewrote_legacy_rows = False
        with self._lock, closing(self._connect()) as db:
            with db:
                db.executescript("""
                    CREATE TABLE IF NOT EXISTS tasks (
                        id TEXT PRIMARY KEY, name TEXT NOT NULL, state TEXT NOT NULL,
                        created_at REAL NOT NULL, updated_at REAL NOT NULL,
                        fingerprint TEXT NOT NULL, bundle_json TEXT NOT NULL,
                        error_json TEXT NOT NULL DEFAULT '{}'
                    );
                    CREATE INDEX IF NOT EXISTS idx_stabilitygrid_updated ON tasks(updated_at DESC);
                """)
                # Rewash both durable JSON columns.  Older builds could retain a
                # credential field in bundle_json or a provider body in error_json;
                # collect those legacy values first so echoes elsewhere in the row
                # are redacted before the credential-bearing fields are removed.
                for row in db.execute("SELECT id,name,bundle_json,error_json FROM tasks").fetchall():
                    try:
                        bundle = json.loads(row["bundle_json"] or "{}")
                    except (TypeError, ValueError):
                        bundle = {}
                    try:
                        error = json.loads(row["error_json"] or "{}")
                    except (TypeError, ValueError):
                        error = {}
                    legacy_secrets = self.secret_values({"bundle": bundle, "error": error})
                    safe_bundle = self.clean(bundle, legacy_secrets, redact_patterns=True)
                    safe_error = self.clean_error(error, legacy_secrets)
                    safe_name = redact_text(row["name"], legacy_secrets, patterns=True)[:160] or "Untitled stress run"
                    encoded_bundle = json.dumps(safe_bundle, ensure_ascii=False)
                    encoded_error = json.dumps(safe_error, ensure_ascii=False)
                    if (
                        encoded_bundle != (row["bundle_json"] or "{}")
                        or encoded_error != (row["error_json"] or "{}")
                        or safe_name != row["name"]
                    ):
                        db.execute(
                            "UPDATE tasks SET name=?,fingerprint=?,bundle_json=?,error_json=? WHERE id=?",
                            (safe_name, self.fingerprint(safe_bundle), encoded_bundle, encoded_error, row["id"]),
                        )
                        rewrote_legacy_rows = True
            # VACUUM runs outside the migration transaction and rebuilds the
            # database file after a legacy-secret rewrite, removing stale page
            # images that a logical SELECT-based test would miss.
            if rewrote_legacy_rows:
                db.execute("VACUUM")

    @staticmethod
    def _field_token(value: Any) -> str:
        return "".join(char for char in str(value or "").lower() if char.isalnum())

    @classmethod
    def secret_values(cls, value: Any) -> Tuple[str, ...]:
        found = []  # type: List[str]

        def collect_strings(item: Any) -> None:
            if isinstance(item, dict):
                for child in item.values():
                    collect_strings(child)
            elif isinstance(item, (list, tuple)):
                for child in item:
                    collect_strings(child)
            elif isinstance(item, str):
                candidates = [item]
                scheme, separator, credential = item.strip().partition(" ")
                if separator and scheme.lower() in {"bearer", "basic", "token"}:
                    candidates.append(credential.strip())
                for candidate in candidates:
                    if (
                        len(candidate) >= 4 and candidate.lower() != "mock"
                        and candidate not in found
                    ):
                        found.append(candidate)

        def visit(item: Any) -> None:
            if isinstance(item, dict):
                for key, child in item.items():
                    if cls._field_token(key) in CREDENTIAL_FIELDS:
                        collect_strings(child)
                    else:
                        visit(child)
            elif isinstance(item, (list, tuple)):
                for child in item:
                    visit(child)

        visit(value)
        return tuple(found)

    @classmethod
    def sanitize(
        cls,
        value: Any,
        secrets: Iterable[Any] = (),
        redact_patterns: bool = False,
    ) -> Any:
        known = list(cls.secret_values(value))
        source = (secrets,) if isinstance(secrets, (str, bytes)) else secrets
        for secret in source:
            exact = str(secret or "")
            if len(exact) >= 4 and exact.lower() != "mock" and exact not in known:
                known.append(exact)

        def scrub(item: Any) -> Any:
            if isinstance(item, dict):
                return {
                    str(key): scrub(child) for key, child in item.items()
                    if cls._field_token(key) not in CREDENTIAL_FIELDS
                }
            if isinstance(item, (list, tuple)):
                return [scrub(child) for child in item]
            return item

        return redact_tree(scrub(value), known, patterns=redact_patterns)

    @classmethod
    def clean(
        cls,
        value: Any,
        secrets: Iterable[Any] = (),
        redact_patterns: bool = False,
    ) -> Dict[str, Any]:
        clean = cls.sanitize(value if isinstance(value, dict) else {}, secrets, redact_patterns)
        return clean if isinstance(clean, dict) else {}

    @staticmethod
    def clean_error(value: Any, secrets: Iterable[Any] = ()) -> Dict[str, Any]:
        if not isinstance(value, dict) or not value:
            return {}
        result = {}
        error_type = redact(value.get("type") or "error", secrets).strip()[:80]
        message = redact(value.get("message") or "The operation failed.", secrets).strip()[:300]
        result["type"] = error_type
        result["message"] = message
        try:
            status = int(value.get("status"))
        except (TypeError, ValueError):
            status = 0
        if 100 <= status <= 599:
            result["status"] = status
        return result

    @staticmethod
    def fingerprint(value: Dict[str, Any]) -> str:
        raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def create(self, name: str, bundle: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        task_id = uuid.uuid4().hex
        now = time.time()
        raw_bundle = bundle or {}
        secrets = self.secret_values(raw_bundle)
        clean = self.clean(raw_bundle, secrets)
        safe_name = redact(name or "Untitled stress run", secrets)[:160] or "Untitled stress run"
        with self._lock, closing(self._connect()) as db, db:
            db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?)", (task_id, safe_name, "DRAFT", now, now, self.fingerprint(clean), json.dumps(clean, ensure_ascii=False), "{}"))
        return self.get(task_id)

    def get(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock, closing(self._connect()) as db:
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        return self._row(row) if row else None

    def list(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock, closing(self._connect()) as db:
            rows = db.execute("SELECT * FROM tasks ORDER BY updated_at DESC LIMIT ?", (max(1, min(200, int(limit))),)).fetchall()
        return [self._row(row, False) for row in rows]

    def update(
        self,
        task_id: str,
        state: Optional[str] = None,
        bundle: Optional[Dict[str, Any]] = None,
        error: Optional[Dict[str, Any]] = None,
        name: Optional[str] = None,
        secrets: Iterable[Any] = (),
    ) -> Optional[Dict[str, Any]]:
        current = self.get(task_id)
        if not current:
            return None
        next_state = state or current["state"]
        if next_state not in STATES:
            raise ValueError("invalid task state")
        raw_bundle = bundle if bundle is not None else current.get("bundle", {})
        discovered = list(self.secret_values(raw_bundle))
        source = (secrets,) if isinstance(secrets, (str, bytes)) else secrets
        for secret in source:
            exact = str(secret or "")
            if len(exact) >= 4 and exact.lower() != "mock" and exact not in discovered:
                discovered.append(exact)
        clean = self.clean(raw_bundle, discovered)
        safe_error = self.clean_error(error or {}, discovered)
        safe_name = redact(name or current["name"], discovered)[:160] or "Untitled stress run"
        now = time.time()
        with self._lock, closing(self._connect()) as db, db:
            db.execute("UPDATE tasks SET name=?,state=?,updated_at=?,fingerprint=?,bundle_json=?,error_json=? WHERE id=?", (
                safe_name, next_state, now, self.fingerprint(clean),
                json.dumps(clean, ensure_ascii=False), json.dumps(safe_error, ensure_ascii=False), task_id,
            ))
        return self.get(task_id)

    def delete(self, task_id: str) -> bool:
        with self._lock, closing(self._connect()) as db, db:
            cursor = db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        return cursor.rowcount > 0

    @staticmethod
    def _row(row: sqlite3.Row, include_bundle: bool = True) -> Dict[str, Any]:
        result = {
            "id": row["id"], "name": row["name"], "state": row["state"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
            "fingerprint": row["fingerprint"], "error": TaskStore.clean_error(json.loads(row["error_json"] or "{}")),
        }
        if include_bundle:
            result["bundle"] = json.loads(row["bundle_json"] or "{}")
        return result
