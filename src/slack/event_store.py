"""Slack 이벤트 영속 idempotency 저장소.

프로세스 재시작 후에도 Slack 재전송 이벤트를 중복 처리하지 않도록
SQLite unique constraint로 원자적 dedup을 보장한다. 메모리 캐시와 달리
재시작해도 최근 처리 이력이 남는다.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from config import config


def _connect() -> sqlite3.Connection:
    path = Path(config.event_store_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=10, isolation_level=None)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS seen_events ("
        "event_id TEXT PRIMARY KEY, "
        "received_at TEXT NOT NULL"
        ")"
    )
    return conn


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def is_duplicate(event_id: str | None) -> bool:
    """이미 처리된 이벤트면 True. 새 이벤트는 이 호출로 즉시 기록되고 False를 반환한다."""
    if not event_id:
        return False
    conn = _connect()
    try:
        try:
            conn.execute(
                "INSERT INTO seen_events (event_id, received_at) VALUES (?, ?)",
                (event_id, _now()),
            )
            return False
        except sqlite3.IntegrityError:
            return True
    finally:
        conn.close()


def cleanup_older_than(days: int) -> int:
    """days일보다 오래된 레코드를 정리하고 삭제된 행 수를 반환한다."""
    if days <= 0:
        return 0
    conn = _connect()
    try:
        cutoff = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days * 86400))
        cursor = conn.execute("DELETE FROM seen_events WHERE received_at < ?", (cutoff,))
        return cursor.rowcount
    finally:
        conn.close()
