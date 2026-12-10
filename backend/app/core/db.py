"""
app/core/db.py — SQLite connection factory (WAL mode, thread-local).
Identical pattern to the proven v3 implementation.
"""
import sqlite3
import threading
import logging
from pathlib import Path
from app.core.config import settings

log = logging.getLogger("forge.db")
_local = threading.local()


def _resolve_path() -> Path:
    p = Path(settings.db_path)
    if not p.is_absolute():
        p = Path(__file__).parent.parent.parent / p
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def get_conn() -> sqlite3.Connection:
    if not getattr(_local, "conn", None):
        path = _resolve_path()
        conn = sqlite3.connect(str(path), timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=30000;")
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA cache_size=-65536;")   # 64 MB page cache
        conn.execute("PRAGMA temp_store=MEMORY;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.commit()
        _local.conn = conn
        log.debug("New WAL connection for thread %s", threading.current_thread().name)
    return _local.conn


def execute(sql: str, params: tuple = (), *, commit: bool = False) -> sqlite3.Cursor:
    cur = get_conn().execute(sql, params)
    if commit:
        get_conn().commit()
    return cur


def fetchone(sql: str, params: tuple = ()) -> sqlite3.Row | None:
    return execute(sql, params).fetchone()


def fetchall(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    return execute(sql, params).fetchall()


SCHEMA = """
CREATE TABLE IF NOT EXISTS telemetry (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_id  TEXT    NOT NULL,
    part_id     TEXT    NOT NULL,
    ts          REAL    NOT NULL,
    channel     TEXT    NOT NULL,
    value       REAL    NOT NULL,
    inserted_at REAL    NOT NULL DEFAULT (unixepoch('now','subsec'))
);
CREATE INDEX IF NOT EXISTS idx_tel_machine_ts ON telemetry(machine_id, ts DESC);
CREATE INDEX IF NOT EXISTS idx_tel_inserted_at ON telemetry(inserted_at);

CREATE TABLE IF NOT EXISTS retention_state (
    key   TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS telemetry_1s (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_id   TEXT NOT NULL,
    part_id      TEXT NOT NULL,
    bucket_ts    REAL NOT NULL,
    channel      TEXT NOT NULL,
    mean         REAL,
    std          REAL,
    min          REAL,
    max          REAL,
    sample_count INTEGER,
    value_sum    REAL,
    value_sq_sum REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tel1s_uniq ON telemetry_1s(machine_id, part_id, bucket_ts, channel);

CREATE TABLE IF NOT EXISTS alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_id  TEXT NOT NULL,
    part_id     TEXT NOT NULL,
    ts          REAL NOT NULL,
    namur_state TEXT NOT NULL,
    risk_score  REAL NOT NULL,
    top_sensor  TEXT,
    attribution TEXT,   -- JSON
    explanation TEXT,
    explain_src TEXT    -- 'template' | 'local_llm' | 'gemini'
);

CREATE TABLE IF NOT EXISTS risk_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    machine_id  TEXT NOT NULL,
    part_id     TEXT NOT NULL,
    ts          REAL NOT NULL,
    risk        REAL NOT NULL,
    namur       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_risk_hist_machine_ts ON risk_history(machine_id, ts);
CREATE INDEX IF NOT EXISTS idx_risk_hist_ts ON risk_history(ts);
CREATE INDEX IF NOT EXISTS idx_tel1s_machine_channel_ts ON telemetry_1s(machine_id, channel, bucket_ts);
CREATE INDEX IF NOT EXISTS idx_tel1s_bucket_ts ON telemetry_1s(bucket_ts);
CREATE INDEX IF NOT EXISTS idx_alerts_machine_ts ON alerts(machine_id, ts DESC);

CREATE TABLE IF NOT EXISTS maintenance_log (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id     INTEGER REFERENCES alerts(id),
    machine_id   TEXT NOT NULL,
    part_id      TEXT NOT NULL,
    created_at   REAL NOT NULL DEFAULT (unixepoch('now','subsec')),
    suggested    TEXT,
    approved_by  TEXT,
    approved_at  REAL,
    notes        TEXT,
    status       TEXT NOT NULL DEFAULT 'pending'   -- pending | approved | done | rejected
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'operator',   -- operator | engineer | admin
    created_at    REAL NOT NULL DEFAULT (unixepoch('now','subsec'))
);

CREATE TABLE IF NOT EXISTS device_keys (
    key_hash  TEXT PRIMARY KEY,
    label     TEXT NOT NULL,
    machine_id TEXT,   -- NULL = any machine
    created_at REAL NOT NULL DEFAULT (unixepoch('now','subsec')),
    active    INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS machine_registry (
    machine_id    TEXT PRIMARY KEY,
    machine_type  TEXT NOT NULL DEFAULT 'cnc_mill',
    display_name  TEXT,
    baseline_state TEXT NOT NULL DEFAULT 'collecting',  -- collecting | trained | active
    baseline_pct  REAL NOT NULL DEFAULT 0.0,
    registered_at REAL NOT NULL DEFAULT (unixepoch('now','subsec'))
);
"""


def _add_missing_columns(conn: sqlite3.Connection, table: str, columns: tuple[tuple[str, str], ...]) -> None:
    existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    if not existing:  # table not created yet (fresh or partial legacy database)
        return
    for col_name, col_type in columns:
        if col_name not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col_name} {col_type}")


def _migrate_schema(conn: sqlite3.Connection) -> None:
    """Idempotent migrations for existing SQLite databases."""
    # Digital twins created in the UI are fed by the built-in simulator; remember them across restarts.
    _add_missing_columns(conn, "machine_registry", (("simulated_twin", "INTEGER NOT NULL DEFAULT 0"),))
    # Alert episodes + lifecycle (open -> acknowledged -> resolved)
    had_status = "status" in {row["name"] for row in conn.execute("PRAGMA table_info(alerts)").fetchall()}
    _add_missing_columns(conn, "alerts", (
        ("status", "TEXT NOT NULL DEFAULT 'open'"),
        ("last_ts", "REAL"),
        ("peak_risk", "REAL"),
        ("occurrences", "INTEGER NOT NULL DEFAULT 1"),
        ("acked_by", "TEXT"),
        ("acked_at", "REAL"),
        ("resolved_by", "TEXT"),
        ("resolved_at", "REAL"),
        ("resolution_note", "TEXT"),
    ))
    if not had_status:
        # Alerts written before lifecycle tracking were one row per 60 s re-alarm and were never
        # closed; importing them as "open" would bury the first real open alert under hundreds.
        conn.execute(
            "UPDATE alerts SET status = 'resolved', resolved_by = 'system', "
            "resolution_note = 'Recorded before alert lifecycle tracking' WHERE status = 'open'"
        )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_part_status ON alerts(machine_id, part_id, status)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_alerts_status ON alerts(status)")
    # Maintenance work orders
    _add_missing_columns(conn, "maintenance_log", (
        ("title", "TEXT"),
        ("priority", "TEXT NOT NULL DEFAULT 'normal'"),
        ("created_by", "TEXT"),
        ("completed_by", "TEXT"),
        ("completed_at", "REAL"),
        ("updated_at", "REAL"),
    ))
    # 1. Add sufficient-statistics columns to telemetry_1s without fabricating legacy counts
    tel1s_cols = {row["name"] for row in conn.execute("PRAGMA table_info(telemetry_1s)").fetchall()}
    for col_name, col_type in (
        ("sample_count", "INTEGER"),
        ("value_sum", "REAL"),
        ("value_sq_sum", "REAL"),
    ):
        if col_name not in tel1s_cols:
            conn.execute(f"ALTER TABLE telemetry_1s ADD COLUMN {col_name} {col_type}")

    # 2. Migrate retention_state.value from REAL to INTEGER if needed
    ret_cols = {row["name"]: str(row["type"]).upper() for row in conn.execute("PRAGMA table_info(retention_state)").fetchall()}
    if ret_cols.get("value", "") == "REAL":
        conn.executescript(
            """
            CREATE TABLE retention_state_new (
                key   TEXT PRIMARY KEY,
                value INTEGER NOT NULL
            );
            INSERT INTO retention_state_new (key, value)
            SELECT key, CAST(value AS INTEGER) FROM retention_state;
            DROP TABLE retention_state;
            ALTER TABLE retention_state_new RENAME TO retention_state;
            """
        )


def init_db() -> None:
    conn = get_conn()
    conn.executescript(SCHEMA)
    _migrate_schema(conn)
    conn.commit()
    log.info("DB initialised at %s", _resolve_path())
