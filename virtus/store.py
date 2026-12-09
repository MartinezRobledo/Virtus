"""SQLite compartido por la interfaz y el servidor MCP."""
import json
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

ZONE = ZoneInfo(os.environ.get("VIRTUS_TZ", "America/Argentina/Buenos_Aires"))
DB = Path(os.environ.get("VIRTUS_DB", Path(__file__).resolve().parents[1] / "data" / "virtus.sqlite3"))
STATUSES = {
    "unknown": "Sin evidencia",
    "observed": "Observada",
    "inferred": "Inferida",
    "skipped": "Omitida",
}


def now():
    return datetime.now(ZONE)


def day_key(value):
    day = date.fromisoformat(value)
    if day.isoformat() != value or not 1900 <= day.year <= 9998:
        raise ValueError("Usá una fecha válida con formato AAAA-MM-DD.")
    return value


def clean(value, limit):
    value = value.strip()
    if not value or len(value) > limit:
        raise ValueError(f"El texto debe tener entre 1 y {limit} caracteres.")
    return value


def connect():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def initialize():
    DB.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(connect()) as con, con:
        con.executescript("""
            CREATE TABLE IF NOT EXISTS entries (
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, body TEXT NOT NULL,
                day TEXT NOT NULL, created_at TEXT NOT NULL,
                source TEXT NOT NULL, processed_at TEXT
            );
            CREATE INDEX IF NOT EXISTS entries_day ON entries(day, created_at);
            CREATE TABLE IF NOT EXISTS plans (
                day TEXT NOT NULL, version INTEGER NOT NULL,
                focus TEXT NOT NULL, items TEXT NOT NULL, published_at TEXT NOT NULL,
                PRIMARY KEY (day, version)
            );
            CREATE TABLE IF NOT EXISTS monitor_devices (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT UNIQUE,
                created_ms INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS monitor_samples (
                device TEXT NOT NULL REFERENCES monitor_devices(id),
                feed TEXT NOT NULL, event_key TEXT NOT NULL,
                start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL,
                subject TEXT NOT NULL, amount REAL, observed_ms INTEGER NOT NULL,
                PRIMARY KEY (device, feed, event_key)
            );
            CREATE INDEX IF NOT EXISTS monitor_sample_time ON monitor_samples(feed, start_ms, end_ms);
            CREATE INDEX IF NOT EXISTS monitor_sample_start ON monitor_samples(start_ms, end_ms);
            CREATE TABLE IF NOT EXISTS monitor_reports (
                device TEXT NOT NULL REFERENCES monitor_devices(id),
                feed TEXT NOT NULL, state TEXT NOT NULL,
                observed_ms INTEGER NOT NULL, received_ms INTEGER NOT NULL,
                last_data_ms INTEGER,
                PRIMARY KEY (device, feed)
            );
            CREATE TABLE IF NOT EXISTS exercise_routes (
                device TEXT NOT NULL REFERENCES monitor_devices(id), route_key TEXT NOT NULL,
                start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL, observed_ms INTEGER NOT NULL,
                title TEXT NOT NULL, points TEXT NOT NULL, PRIMARY KEY (device, route_key)
            );
            CREATE INDEX IF NOT EXISTS exercise_routes_time ON exercise_routes(end_ms, start_ms);
            CREATE TABLE IF NOT EXISTS monitor_cursors (
                bucket TEXT PRIMARY KEY, end_ms INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS checkins (
                day TEXT PRIMARY KEY, routine TEXT NOT NULL, environment TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS goals (
                id TEXT PRIMARY KEY, created_day TEXT NOT NULL, title TEXT NOT NULL,
                reason TEXT NOT NULL, importance INTEGER NOT NULL, due TEXT,
                unit TEXT NOT NULL, baseline REAL NOT NULL, target REAL NOT NULL, criterion TEXT NOT NULL,
                cue TEXT NOT NULL, place TEXT NOT NULL, action TEXT NOT NULL,
                setup TEXT NOT NULL, reward TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS goal_evidence (
                goal_id TEXT NOT NULL REFERENCES goals(id), day TEXT NOT NULL, value REAL NOT NULL,
                note TEXT NOT NULL, PRIMARY KEY(goal_id, day)
            );
            CREATE TABLE IF NOT EXISTS habit_reviews (
                goal_id TEXT NOT NULL REFERENCES goals(id), day TEXT NOT NULL, outcome TEXT NOT NULL,
                note TEXT NOT NULL, PRIMARY KEY(goal_id, day)
            );
            CREATE TABLE IF NOT EXISTS goal_intents (
                id TEXT PRIMARY KEY, created_day TEXT NOT NULL, title TEXT NOT NULL,
                archived INTEGER NOT NULL DEFAULT 0
            );
            INSERT OR IGNORE INTO goal_intents (id, created_day, title, archived)
                SELECT id, created_day, title, archived FROM goals;
            CREATE TABLE IF NOT EXISTS goal_intent_reviews (
                goal_id TEXT NOT NULL REFERENCES goal_intents(id), day TEXT NOT NULL, outcome TEXT NOT NULL,
                note TEXT NOT NULL, PRIMARY KEY(goal_id, day)
            );
            INSERT OR IGNORE INTO goal_intent_reviews (goal_id, day, outcome, note)
                SELECT goal_id, day, outcome, note FROM habit_reviews;
            CREATE TABLE IF NOT EXISTS checkpoints (
                id TEXT PRIMARY KEY, goal_id TEXT NOT NULL REFERENCES goal_intents(id),
                kind TEXT NOT NULL, title TEXT NOT NULL, prompt TEXT NOT NULL,
                opens TEXT NOT NULL, due TEXT NOT NULL, spec TEXT NOT NULL,
                final INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS checkpoints_goal ON checkpoints(goal_id, due, created_at);
            CREATE TABLE IF NOT EXISTS checkpoint_attempts (
                id TEXT PRIMARY KEY, checkpoint_id TEXT NOT NULL REFERENCES checkpoints(id),
                body TEXT NOT NULL, report TEXT, created_at TEXT NOT NULL,
                verdict TEXT, score INTEGER, feedback TEXT, reviewed_at TEXT
            );
            CREATE INDEX IF NOT EXISTS checkpoint_attempt_date ON checkpoint_attempts(checkpoint_id, created_at);
            CREATE TABLE IF NOT EXISTS agent_messages (
                id TEXT PRIMARY KEY, goal_id TEXT REFERENCES goal_intents(id),
                author TEXT NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL,
                reply_to TEXT REFERENCES agent_messages(id), created_at TEXT NOT NULL, handled_at TEXT
            );
            CREATE UNIQUE INDEX IF NOT EXISTS agent_message_one_reply ON agent_messages(reply_to) WHERE author='user';
            CREATE TABLE IF NOT EXISTS character_profiles (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, summary TEXT NOT NULL,
                checkpoint_ids TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS character_snapshots (
                id TEXT PRIMARY KEY, payload TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS agent_analyses (
                id TEXT PRIMARY KEY, state TEXT NOT NULL, requested_at TEXT NOT NULL,
                lease TEXT, lease_until TEXT, finished_at TEXT, summary TEXT
            );
            CREATE TABLE IF NOT EXISTS spatial_layouts (
                version INTEGER PRIMARY KEY, payload TEXT NOT NULL, saved_at TEXT NOT NULL
            );
        """)


def save_entry(entry_id, kind, body, day, source):
    with closing(connect()) as con, con:
        return write_entry(con, entry_id, kind, body, day, source)


def write_entry(con, entry_id, kind, body, day, source):
    entry_id = clean(entry_id, 100)
    day = day_key(day)
    body = clean(body, 2000)
    if kind not in {"activity", "context"}:
        raise ValueError("Elegí actividad o contexto.")
    con.execute("""
        INSERT INTO entries (id, kind, body, day, created_at, source)
        VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING
    """, (entry_id, kind, body, day, now().isoformat(timespec="seconds"), source))
    entry = dict(con.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone())
    if (entry["kind"], entry["body"], entry["day"], entry["source"]) != (kind, body, day, source):
        raise ValueError("Ese identificador ya corresponde a otro registro.")
    return entry


def entries(start, end, limit=100, pending=False):
    start, end = day_key(start), day_key(end)
    if start > end or not 1 <= limit <= 100:
        raise ValueError("Revisá las fechas y usá un límite entre 1 y 100.")
    with closing(connect()) as con:
        rows = con.execute("""
            SELECT * FROM entries
            WHERE day BETWEEN ? AND ?
              AND (? = 0 OR (kind = 'context' AND processed_at IS NULL))
            ORDER BY day DESC, created_at DESC, rowid DESC LIMIT ?
        """, (start, end, pending, limit)).fetchall()
        return [dict(row) for row in rows]


def pending_count():
    with closing(connect()) as con:
        return con.execute("""
            SELECT count(*) FROM entries WHERE kind = 'context' AND processed_at IS NULL
        """).fetchone()[0]


def mark_processed(entry_id):
    with closing(connect()) as con, con:
        cursor = con.execute("""
            UPDATE entries SET processed_at = COALESCE(processed_at, ?)
            WHERE id = ? AND kind = 'context'
        """, (now().isoformat(timespec="seconds"), entry_id))
        if not cursor.rowcount:
            raise ValueError("No se encontró la nota de contexto.")
        return dict(con.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone())


def decode_plan(row):
    if row is None:
        return None
    plan = dict(row)
    plan["items"] = json.loads(plan["items"])
    return plan


def get_plan(day, version=None):
    day = day_key(day)
    with closing(connect()) as con:
        return decode_plan(con.execute("""
            SELECT * FROM plans WHERE day = ? AND (? IS NULL OR version = ?)
            ORDER BY version DESC LIMIT 1
        """, (day, version, version)).fetchone())


def last_plan_day(before):
    with closing(connect()) as con:
        return con.execute("SELECT max(day) FROM plans WHERE day < ?", (before,)).fetchone()[0]


def publish_plan(day, focus, items, expected_version):
    day, focus = day_key(day), clean(focus, 280)
    if not 1 <= len(items) <= 30:
        raise ValueError("El plan debe tener entre 1 y 30 actividades.")
    normalized = []
    for item in items:
        hour = item.get("time")
        if hour is not None and time.fromisoformat(hour).isoformat(timespec="minutes") != hour:
            raise ValueError("Usá una hora local con formato HH:MM.")
        minutes = item.get("minutes")
        if minutes is not None and not 1 <= minutes <= 1440:
            raise ValueError("La duración debe estar entre 1 y 1440 minutos.")
        status = item.get("status", "unknown")
        if status not in STATUSES:
            raise ValueError("Estado de actividad desconocido.")
        record = {
            "title": clean(item["title"], 160),
            "time": hour,
            "minutes": minutes,
            "status": status,
            "goal": clean(item["goal"], 160) if item.get("goal") else None,
        }
        if item.get("habit"):
            details = item["habit"]
            record["habit"] = {
                key: clean(details[key], limit)
                for key, limit in (("cue", 90), ("place", 90), ("setup", 220), ("reward", 120))
            }
            if details.get("energy_period"):
                record["habit"]["energy_period"] = clean(details["energy_period"], 32)
            for field in ("stage", "experiment_started", "reviewed_through"):
                if details.get(field):
                    record["habit"][field] = clean(details[field], 32)
            if details.get("goal_id"):
                record["habit"]["goal_id"] = clean(details["goal_id"], 40)
        normalized.append(record)
    normalized.sort(key=lambda item: item["time"] or "24:00")
    with closing(connect()) as con, con:
        con.execute("BEGIN IMMEDIATE")
        current = decode_plan(con.execute("""
            SELECT * FROM plans WHERE day = ? ORDER BY version DESC LIMIT 1
        """, (day,)).fetchone())
        version = current["version"] if current else 0
        if current and current["focus"] == focus and current["items"] == normalized:
            return current
        if version != expected_version:
            raise ValueError(f"El plan cambió. Consultá la versión {version} antes de publicar.")
        published_at = now().isoformat(timespec="seconds")
        con.execute("INSERT INTO plans VALUES (?, ?, ?, ?, ?)", (
            day, version + 1, focus, json.dumps(normalized, ensure_ascii=False), published_at,
        ))
        return {
            "day": day, "version": version + 1, "focus": focus,
            "items": normalized, "published_at": published_at,
        }
