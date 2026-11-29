"""Persistent, local experience records for future creative orchestration.

This stores observations and validated outcomes; it does not learn autonomously.
"""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

MAX_KIND_CHARS = 128
MAX_SUMMARY_CHARS = 512
MAX_PAYLOAD_BYTES = 256 * 1024
MAX_TAGS = 64
MAX_TAG_CHARS = 96
MAX_SEARCH_CHARS = 1024


class ExperienceMemory:
    """Small SQLite store. The caller chooses what to remember and retrieve."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS experiences (
                id INTEGER PRIMARY KEY, kind TEXT NOT NULL, summary TEXT NOT NULL,
                payload TEXT NOT NULL, tags TEXT NOT NULL, created REAL NOT NULL
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS experience_kind_created ON experiences(kind, created DESC)")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA busy_timeout=10000")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def remember(self, kind: str, summary: str, payload: dict[str, Any] | None = None,
                 tags: list[str] | None = None) -> int:
        if not isinstance(kind, str) or not kind.strip() or len(kind) > MAX_KIND_CHARS:
            raise ValueError(f"kind must be non-empty text of at most {MAX_KIND_CHARS} characters")
        if not isinstance(summary, str) or not summary.strip() or len(summary) > MAX_SUMMARY_CHARS:
            raise ValueError(f"summary must be non-empty text of at most {MAX_SUMMARY_CHARS} characters")
        if payload is not None and not isinstance(payload, dict):
            raise ValueError("payload must be a JSON object")
        value = payload or {}
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True)
        if len(encoded.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise ValueError(f"payload exceeds {MAX_PAYLOAD_BYTES} UTF-8 bytes")
        if tags is not None and (not isinstance(tags, list) or len(tags) > MAX_TAGS):
            raise ValueError(f"tags must be a list of at most {MAX_TAGS} strings")
        if any(not isinstance(tag, str) or not tag.strip() or len(tag) > MAX_TAG_CHARS for tag in tags or []):
            raise ValueError(f"each tag must be non-empty text of at most {MAX_TAG_CHARS} characters")
        with self._connect() as db:
            cur = db.execute(
                "INSERT INTO experiences(kind,summary,payload,tags,created) VALUES(?,?,?,?,?)",
                (kind, summary, encoded, json.dumps(sorted(set(tags or []))), time.time()),
            )
            return int(cur.lastrowid)

    def recent(self, limit: int = 20, *, kind: str | None = None) -> list[dict[str, Any]]:
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        with self._connect() as db:
            db.row_factory = sqlite3.Row
            if kind:
                rows = db.execute("SELECT * FROM experiences WHERE kind=? ORDER BY created DESC LIMIT ?", (kind, limit))
            else:
                rows = db.execute("SELECT * FROM experiences ORDER BY created DESC LIMIT ?", (limit,))
            return [{**dict(r), "payload": json.loads(r["payload"]), "tags": json.loads(r["tags"])} for r in rows]

    def search(self, text: str, limit: int = 20, *, kind: str | None = None,
               tags: list[str] | None = None) -> list[dict[str, Any]]:
        """Search summary and payload text, optionally filtering by kind and tags.

        Search terms are literal. When tags are supplied, every requested tag
        must be present on a record.
        """
        if not isinstance(text, str) or len(text) > MAX_SEARCH_CHARS:
            raise ValueError(f"search text must be at most {MAX_SEARCH_CHARS} characters")
        if kind is not None and (not isinstance(kind, str) or len(kind) > MAX_KIND_CHARS):
            raise ValueError(f"kind must be text of at most {MAX_KIND_CHARS} characters")
        if tags is not None and (not isinstance(tags, list) or len(tags) > MAX_TAGS):
            raise ValueError(f"tags must be a list of at most {MAX_TAGS} strings")
        if any(not isinstance(tag, str) or not tag.strip() or len(tag) > MAX_TAG_CHARS for tag in tags or []):
            raise ValueError(f"each tag must be non-empty text of at most {MAX_TAG_CHARS} characters")
        if not text.strip() and not tags:
            return []
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        requested_tags = sorted(set(tags or []))
        clauses: list[str] = []
        params: list[Any] = []
        if text.strip():
            needle = "%" + text.replace("%", "\\%").replace("_", "\\_") + "%"
            clauses.append("(summary LIKE ? ESCAPE '\\' OR payload LIKE ? ESCAPE '\\')")
            params.extend((needle, needle))
        if kind:
            clauses.append("kind=?")
            params.append(kind)
        for tag in requested_tags:
            clauses.append("EXISTS (SELECT 1 FROM json_each(experiences.tags) WHERE json_each.value=?)")
            params.append(tag)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        params.append(limit)
        with self._connect() as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT * FROM experiences" + where + " ORDER BY created DESC, id DESC LIMIT ?",
                params,
            )
            return [{**dict(r), "payload": json.loads(r["payload"]), "tags": json.loads(r["tags"])} for r in rows]
