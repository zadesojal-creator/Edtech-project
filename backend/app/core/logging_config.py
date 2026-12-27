"""Centralized Structured JSON Logging, Secret Redaction, Request IDs & Bounded Ring Buffer."""
from __future__ import annotations

from collections import deque
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import re
import sys
import threading
from typing import Any

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)

_REDACT_KEYS = (
    "password",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "private_key",
    "file_bytes",
    "raw_resume",
    "reset_token",
    "service_key",
    "smtp_password",
    "db_url",
    "database_url",
)

_CONTROL_CHAR_RE = re.compile(r"[\r\n\x00-\x1f\x7f]+")


def sanitize_log_text(value: Any, max_len: int = 1000) -> str:
    text = _CONTROL_CHAR_RE.sub(" ", str(value)).strip()
    return text[:max_len]


def redact_mapping(data: dict[str, Any] | None) -> dict[str, Any]:
    if not data:
        return {}
    clean: dict[str, Any] = {}
    for k, v in data.items():
        key_l = str(k).lower()
        if any(rk in key_l for rk in _REDACT_KEYS):
            clean[str(k)] = "[REDACTED]"
        elif isinstance(v, dict):
            clean[str(k)] = redact_mapping(v)
        elif isinstance(v, list):
            clean[str(k)] = [
                redact_mapping(i) if isinstance(i, dict) else sanitize_log_text(i, 300)
                for i in v[:50]
            ]
        elif v is None or isinstance(v, (bool, int, float)):
            clean[str(k)] = v
        else:
            clean[str(k)] = sanitize_log_text(v, 500)
    return clean


def _build_log_entry(record: logging.LogRecord) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
        "level": record.levelname,
        "logger": record.name,
        "message": sanitize_log_text(record.getMessage(), 1500),
    }
    req_id = getattr(record, "request_id", None) or request_id_ctx.get()
    if req_id:
        entry["request_id"] = req_id

    extra_fields = getattr(record, "fields", None)
    if isinstance(extra_fields, dict):
        entry.update(redact_mapping(extra_fields))

    if record.exc_info and record.exc_info[0] is not None:
        entry["error_type"] = record.exc_info[0].__name__
        entry["error_detail"] = sanitize_log_text(record.exc_info[1], 800)

    return entry


class JSONFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(_build_log_entry(record), ensure_ascii=False)


class RingBufferHandler(logging.Handler):
    """Thread-safe bounded in-memory log buffer powering Admin Runtime Logs view."""

    def __init__(self, maxlen: int = 500) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._buffer: deque[dict[str, Any]] = deque(maxlen=maxlen)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            entry = _build_log_entry(record)
            with self._lock:
                self._buffer.append(entry)
        except Exception:
            pass

    def query(
        self,
        *,
        level: str | None = None,
        event: str | None = None,
        search: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        lvl = level.strip().upper() if level else None
        evt = event.strip().lower() if event else None
        q = search.strip().lower() if search else None
        cap = max(1, min(limit, 500))

        with self._lock:
            items = list(reversed(self._buffer))

        out: list[dict[str, Any]] = []
        for item in items:
            if lvl and lvl != "ALL" and item.get("level") != lvl:
                continue
            if evt and evt not in str(item.get("event", "")).lower():
                continue
            if q:
                blob = json.dumps(item, ensure_ascii=False).lower()
                if q not in blob:
                    continue
            out.append(item)
            if len(out) >= cap:
                break
        return out


_ring_handler = RingBufferHandler(maxlen=500)
_configured = False


def configure_logging() -> logging.Logger:
    """Idempotently configure structured logging for SkillBridge AI."""
    global _configured
    from app.core.config import get_settings

    settings = get_settings()
    app_logger = logging.getLogger("skillbridge")
    level_name = (settings.LOG_LEVEL or "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    app_logger.setLevel(level)

    if _configured:
        return app_logger

    app_logger.propagate = False
    formatter: logging.Formatter
    if (settings.LOG_FORMAT or "json").lower() == "text":
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
        )
    else:
        formatter = JSONFormatter()

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setLevel(level)
    stream_handler.setFormatter(formatter)
    app_logger.addHandler(stream_handler)

    _ring_handler.setLevel(level)
    app_logger.addHandler(_ring_handler)

    log_file = (settings.LOG_FILE_PATH or "").strip()
    if log_file:
        try:
            parent = os.path.dirname(log_file)
            if parent:
                os.makedirs(parent, exist_ok=True)
            file_handler = RotatingFileHandler(
                log_file,
                maxBytes=5 * 1024 * 1024,
                backupCount=3,
                encoding="utf-8",
            )
            file_handler.setLevel(level)
            file_handler.setFormatter(JSONFormatter())
            app_logger.addHandler(file_handler)
        except Exception as exc:
            app_logger.warning(
                "Could not initialize rotating file log handler.",
                extra={"fields": {"event": "log_file_init_failed", "error": str(exc)}},
            )

    _configured = True
    return app_logger


def get_app_logger(name: str = "skillbridge") -> logging.Logger:
    if not _configured:
        configure_logging()
    return logging.getLogger(name if name.startswith("skillbridge") else f"skillbridge.{name}")


def get_recent_runtime_logs(
    *,
    level: str | None = None,
    event: str | None = None,
    search: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    return _ring_handler.query(level=level, event=event, search=search, limit=limit)
