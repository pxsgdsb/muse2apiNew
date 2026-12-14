"""SQLite and PostgreSQL helpers for muse-proxy."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Iterator
from urllib.parse import urlparse

from psycopg import Connection
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import _base_settings

_POSTGRES_SCHEMES = ("postgresql://", "postgres://")
_POSTGRES_NOW = "to_char(CURRENT_TIMESTAMP AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')"


def uses_postgres() -> bool:
    return _base_settings().database_url.strip().startswith(_POSTGRES_SCHEMES)


def _configure_postgres(conn: Connection) -> None:
    with conn.transaction():
        conn.execute("SET search_path TO muse2api")


@lru_cache(maxsize=1)
def _postgres_pool(database_url: str) -> ConnectionPool:
    return ConnectionPool(
        database_url,
        min_size=1,
        max_size=4,
        timeout=10,
        kwargs={"connect_timeout": 5, "row_factory": dict_row, "prepare_threshold": None},
        configure=_configure_postgres,
        check=ConnectionPool.check_connection,
        open=True,
    )


class _PostgresConnection:
    def __init__(self, conn: Connection) -> None:
        self._conn = conn

    def execute(self, query: str, params=()):
        query = query.replace("datetime('now')", _POSTGRES_NOW)
        query = query.replace("ifnull(", "COALESCE(").replace(" LIKE ", " ILIKE ")
        if params:
            query = query.replace("%", "%%").replace("?", "%s")
        return self._conn.execute(query, params or None)

# No card columns anywhere.
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS admin_sessions (
    sid TEXT PRIMARY KEY,
    "user" TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS call_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    path TEXT NOT NULL,
    method TEXT NOT NULL DEFAULT 'POST',
    api_type TEXT,
    model TEXT,
    stream INTEGER NOT NULL DEFAULT 0,
    status INTEGER,
    upstream_status INTEGER,
    latency_ms INTEGER,
    source TEXT NOT NULL DEFAULT 'external',
    key_prefix TEXT,
    key_id INTEGER,
    error TEXT,
    prompt_preview TEXT,
    upstream_task_id TEXT,
    media_urls TEXT,
    request_id TEXT
);

CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    token_hash TEXT NOT NULL UNIQUE,
    token_prefix TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'user',
    enabled INTEGER NOT NULL DEFAULT 1,
    quota_total INTEGER,
    quota_used INTEGER NOT NULL DEFAULT 0,
    daily_limit INTEGER,
    daily_used INTEGER NOT NULL DEFAULT 0,
    daily_reset_on TEXT,
    models_allow TEXT,
    expires_at TEXT,
    last_used_at TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_api_keys_hash ON api_keys(token_hash);
CREATE INDEX IF NOT EXISTS idx_call_logs_created ON call_logs(created_at);
CREATE INDEX IF NOT EXISTS idx_call_logs_status ON call_logs(status);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    level TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS signup_items (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    secret_enc TEXT,
    mail_ready INTEGER NOT NULL DEFAULT 0,
    region TEXT,
    country TEXT,
    proxy TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    profile_json TEXT NOT NULL DEFAULT '{}',
    otp_meta_json TEXT NOT NULL DEFAULT '{}',
    payment_ref TEXT,
    payment_provider TEXT,
    payment_resumed_at TEXT,
    cookie_preview TEXT,
    cookie_blob TEXT,
    into_pool INTEGER NOT NULL DEFAULT 1,
    upstream_account_id TEXT,
    card_id TEXT,
    tries INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    message TEXT,
    csrf_meta_enc TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    activated_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_signup_email ON signup_items(email);
CREATE INDEX IF NOT EXISTS idx_signup_status ON signup_items(status);

CREATE TABLE IF NOT EXISTS signup_task_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT,
    level TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_signup_logs_id ON signup_task_logs(id);

CREATE TABLE IF NOT EXISTS refill_items (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL,
    secret_enc TEXT,
    mail_ready INTEGER NOT NULL DEFAULT 0,
    region TEXT,
    into_pool INTEGER NOT NULL DEFAULT 1,
    mode TEXT NOT NULL DEFAULT 'signup',
    status TEXT NOT NULL DEFAULT 'pending',
    cookie_preview TEXT,
    upstream_account_id TEXT,
    signup_item_id TEXT,
    tries INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_refill_email ON refill_items(email);
CREATE INDEX IF NOT EXISTS idx_refill_status ON refill_items(status);

CREATE TABLE IF NOT EXISTS keepalive_jobs (
    id TEXT PRIMARY KEY,
    action TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'all',
    account_ids TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    total INTEGER NOT NULL DEFAULT 0,
    done INTEGER NOT NULL DEFAULT 0,
    ok_count INTEGER NOT NULL DEFAULT 0,
    fail_count INTEGER NOT NULL DEFAULT 0,
    stop_requested INTEGER NOT NULL DEFAULT 0,
    message TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS keepalive_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT,
    account_id TEXT,
    level TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_ka_logs_job ON keepalive_logs(job_id);

CREATE TABLE IF NOT EXISTS r2_accounts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    bucket TEXT NOT NULL,
    prefix TEXT NOT NULL DEFAULT 'generated',
    region TEXT NOT NULL DEFAULT 'auto',
    endpoint TEXT,
    public_url TEXT,
    access_key_id TEXT,
    secret_enc TEXT,
    quota INTEGER NOT NULL DEFAULT 0,
    used INTEGER NOT NULL DEFAULT 0,
    objects INTEGER NOT NULL DEFAULT 0,
    uploads INTEGER NOT NULL DEFAULT 0,
    fails INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1,
    partial INTEGER NOT NULL DEFAULT 0,
    usage_at TEXT,
    usage_err TEXT,
    last_err TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_r2_name ON r2_accounts(name);

CREATE TABLE IF NOT EXISTS cards (
    id TEXT PRIMARY KEY,
    brand TEXT NOT NULL DEFAULT '',
    bin TEXT NOT NULL DEFAULT '',
    last4 TEXT NOT NULL DEFAULT '',
    pan_hash TEXT NOT NULL DEFAULT '',
    exp_month INTEGER NOT NULL DEFAULT 0,
    exp_year INTEGER NOT NULL DEFAULT 0,
    holder TEXT NOT NULL DEFAULT '',
    zip TEXT NOT NULL DEFAULT '',
    country TEXT NOT NULL DEFAULT 'US',
    state TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    data_enc TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'available',
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    used_by_item TEXT,
    used_at TEXT,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_cards_status ON cards(status);
CREATE INDEX IF NOT EXISTS idx_cards_pan ON cards(pan_hash);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS pool_accounts (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL DEFAULT '',
    email TEXT,
    name TEXT,
    password_enc TEXT,
    cookie_enc TEXT,
    fingerprint_json TEXT,
    proxy_json TEXT,
    status TEXT NOT NULL DEFAULT 'unknown',
    enabled INTEGER NOT NULL DEFAULT 1,
    ok INTEGER,
    quota_cache TEXT,
    cooldown_until INTEGER,
    daily_used INTEGER NOT NULL DEFAULT 0,
    daily_reset_on TEXT,
    e408_streak INTEGER NOT NULL DEFAULT 0,
    assigned INTEGER,
    expires_at INTEGER,
    last_used_at TEXT,
    last_keepalive_at TEXT,
    checked_at TEXT,
    use_count INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    signup_item_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pool_accounts_email ON pool_accounts(email);
CREATE INDEX IF NOT EXISTS idx_pool_accounts_enabled ON pool_accounts(enabled);

CREATE TABLE IF NOT EXISTS pool_account_meta (
    upstream_id TEXT PRIMARY KEY,
    email TEXT,
    name TEXT,
    password_enc TEXT,
    fingerprint_json TEXT,
    signup_item_id TEXT,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pool_meta_email ON pool_account_meta(email);
CREATE INDEX IF NOT EXISTS idx_pool_meta_signup ON pool_account_meta(signup_item_id);

CREATE TABLE IF NOT EXISTS invite_codes (
    code TEXT PRIMARY KEY,
    owner_email TEXT NOT NULL DEFAULT '',
    owner_ref TEXT NOT NULL DEFAULT '',
    max_uses INTEGER NOT NULL DEFAULT 30,
    use_count INTEGER NOT NULL DEFAULT 0,
    uses_remaining INTEGER NOT NULL DEFAULT 30,
    status TEXT NOT NULL DEFAULT 'active',
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_invite_codes_status ON invite_codes(status, uses_remaining);

CREATE TABLE IF NOT EXISTS engine_tasks (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    run_id TEXT NOT NULL,
    payload TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_engine_tasks_created ON engine_tasks(created_at);
CREATE INDEX IF NOT EXISTS idx_engine_tasks_active ON engine_tasks(run_id, kind, status);
"""

_CALL_LOG_EXTRA = [
    ("api_type", "TEXT"),
    ("stream", "INTEGER NOT NULL DEFAULT 0"),
    ("prompt_preview", "TEXT"),
    ("upstream_task_id", "TEXT"),
    ("media_urls", "TEXT"),
    ("key_id", "INTEGER"),
    ("account", "TEXT"),
    ("account_id", "TEXT"),
    ("attempts_json", "TEXT"),
    ("log_json", "TEXT"),
]


def _sqlite_path(database_url: str) -> Path:
    if database_url.startswith("sqlite:///"):
        raw = database_url[len("sqlite:///") :]
    elif database_url.startswith("sqlite://"):
        raw = database_url[len("sqlite://") :]
    else:
        parsed = urlparse(database_url)
        raw = parsed.path or database_url
    path = Path(raw)
    if not path.is_absolute():
        from app.config import ROOT_DIR

        path = (ROOT_DIR / path).resolve()
    return path


def db_path() -> Path:
    database_url = _base_settings().database_url.strip()
    if "://" in database_url and not database_url.startswith("sqlite://"):
        raise ValueError("Expected a SQLite path or sqlite:// DATABASE_URL")
    path = _sqlite_path(database_url)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def connect() -> sqlite3.Connection:
    path = db_path()
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def get_db(*, write_lock: bool = False) -> Iterator[sqlite3.Connection | _PostgresConnection]:
    if uses_postgres():
        pool = _postgres_pool(_base_settings().database_url.strip())
        with pool.connection() as conn:
            yield _PostgresConnection(conn)
        return

    conn = connect()
    try:
        if write_lock:
            conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _add_columns(
    conn: sqlite3.Connection | _PostgresConnection,
    table: str,
    columns: list[tuple[str, str]],
) -> None:
    if isinstance(conn, _PostgresConnection):
        rows = conn.execute(
            "SELECT column_name AS name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = ?",
            (table,),
        ).fetchall()
    else:
        rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    existing = {row["name"] for row in rows}
    for name, declaration in columns:
        if name not in existing:
            if isinstance(conn, _PostgresConnection):
                declaration = declaration.replace("INTEGER", "BIGINT")
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")


def init_db() -> Path | None:
    path = None if uses_postgres() else db_path()
    with get_db() as conn:
        if isinstance(conn, _PostgresConnection):
            conn.execute("SELECT pg_advisory_xact_lock(hashtext('muse2api.schema'))")
            conn.execute("CREATE SCHEMA IF NOT EXISTS muse2api")
            schema_sql = SCHEMA_SQL.replace(
                "INTEGER PRIMARY KEY AUTOINCREMENT",
                "BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY",
            ).replace("INTEGER", "BIGINT")
            for statement in schema_sql.strip().rstrip(";").split(";"):
                conn.execute(statement)
        else:
            conn.executescript(SCHEMA_SQL)
        _add_columns(conn, "call_logs", _CALL_LOG_EXTRA)
        _add_columns(conn, "signup_items", [("card_id", "TEXT")])
        _add_columns(conn, "cards", [("fail_count", "INTEGER NOT NULL DEFAULT 0")])
        _add_columns(conn, "pool_accounts", [
            ("cooldown_until", "INTEGER"),
            ("daily_used", "INTEGER NOT NULL DEFAULT 0"),
            ("daily_reset_on", "TEXT"),
            ("e408_streak", "INTEGER NOT NULL DEFAULT 0"),
            ("assigned", "INTEGER"),
        ])
        conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
            "updated_at=datetime('now')",
            ("schema_version", "12"),
        )
        conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
            "updated_at=datetime('now')",
            ("app", "muse-proxy"),
        )
    return path
