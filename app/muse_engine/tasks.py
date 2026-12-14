"""Persistent state for asynchronous image and video generation."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from app.config import DATA_DIR
from app.db import get_db, uses_postgres

_RUN_ID = uuid.uuid4().hex
_ACTIVE = ("queued", "processing")

_INSERT_TASK = """
    INSERT INTO engine_tasks(id, kind, status, created_at, run_id, payload)
    VALUES (?, ?, ?, ?, ?, ?)
"""


def import_legacy_tasks() -> None:
    if uses_postgres():
        return
    try:
        legacy = json.loads((DATA_DIR / "engine_tasks.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(legacy, dict):
        return
    with get_db() as conn:
        for task_id, task in legacy.items():
            if not isinstance(task, dict):
                continue
            conn.execute(
                _INSERT_TASK + " ON CONFLICT(id) DO NOTHING",
                (
                    task_id,
                    task.get("kind") or "",
                    task.get("status") or "",
                    task.get("created_at") or 0,
                    "",
                    json.dumps(task, ensure_ascii=False),
                ),
            )


def _task_view(row: Any) -> dict[str, Any]:
    task = json.loads(row["payload"])
    if row["run_id"] != _RUN_ID and task.get("status") in _ACTIVE:
        task.update(status="failed", error="服务进程已退出，原生成任务已中断")
    return task


def create_task(kind: str, prompt: str) -> dict[str, Any]:
    task_id = "task_" + uuid.uuid4().hex[:20]
    now = int(time.time())
    task = {
        "id": task_id,
        "object": "task",
        "kind": kind,
        "prompt": prompt,
        "status": "queued",
        "progress": 0,
        "created_at": now,
        "updated_at": now,
        "result": None,
        "error": None,
    }
    with get_db() as conn:
        conn.execute(
            _INSERT_TASK,
            (task_id, kind, "queued", now, _RUN_ID, json.dumps(task, ensure_ascii=False)),
        )
    return task


def update_task(tid: str, **kw: Any) -> dict[str, Any] | None:
    query = "SELECT payload FROM engine_tasks WHERE id=?"
    if uses_postgres():
        query += " FOR UPDATE"
    with get_db(write_lock=True) as conn:
        row = conn.execute(query, (tid,)).fetchone()
        if not row:
            return None
        task = json.loads(row["payload"])
        task.update(kw, updated_at=int(time.time()))
        conn.execute(
            "UPDATE engine_tasks SET status=?, payload=? WHERE id=?",
            (task["status"], json.dumps(task, ensure_ascii=False), tid),
        )
    return task


def get_task(tid: str) -> dict[str, Any] | None:
    with get_db() as conn:
        row = conn.execute(
            "SELECT run_id, payload FROM engine_tasks WHERE id=?", (tid,)
        ).fetchone()
    return _task_view(row) if row else None


def count_active(kind: str) -> int:
    with get_db() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS total FROM engine_tasks "
            "WHERE run_id=? AND kind=? AND status IN (?, ?)",
            (_RUN_ID, kind, *_ACTIVE),
        ).fetchone()
    return int(row["total"])


def list_tasks(limit: int = 200) -> list[dict]:
    with get_db() as conn:
        rows = conn.execute(
            "SELECT run_id, payload FROM engine_tasks ORDER BY created_at DESC, id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [_task_view(row) for row in rows]
