"""SQLite schema and queries. One short-lived connection per call; WAL so the UI can poll events."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LISTING_COLS = [
    "id", "source", "url", "address", "unit", "zip", "neighborhood", "lat", "lon", "price", "beds",
    "baths", "sqft", "description", "photos", "contact_name", "contact_phone", "contact_email",
    "listed_date", "dup_info", "scam_score", "scam_level", "scam_reasons", "injection_flag",
]
JSON_COLS = ("photos", "dup_info", "scam_reasons")

DATA_SCHEMA = """
CREATE TABLE listings (
  id TEXT PRIMARY KEY, source TEXT, url TEXT, address TEXT, unit TEXT, zip TEXT, neighborhood TEXT,
  lat REAL, lon REAL, price INTEGER, beds INTEGER, baths REAL, sqft INTEGER, description TEXT,
  photos TEXT, contact_name TEXT, contact_phone TEXT, contact_email TEXT, listed_date TEXT,
  dup_info TEXT, scam_score INTEGER, scam_level TEXT, scam_reasons TEXT, injection_flag INTEGER,
  address_key TEXT, block_key TEXT);
CREATE INDEX idx_listings_price ON listings(price);
CREATE TABLE buildings (address_key TEXT PRIMARY KEY, evictions_5y INTEGER, evictions_10y INTEGER, complaints_3y INTEGER);
CREATE TABLE crime_counts (listing_id TEXT PRIMARY KEY, count_12m INTEGER);
CREATE TABLE medians (zip TEXT, beds INTEGER, median REAL, n INTEGER, PRIMARY KEY (zip, beds));
"""
DATA_TABLES = ("listings", "buildings", "crime_counts", "medians")

APP_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, created_at TEXT, last_results TEXT, last_flagged TEXT);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, content TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS profile (session_id TEXT PRIMARY KEY, filters TEXT, importance TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, ts TEXT, node TEXT, summary TEXT, status TEXT, ms INTEGER);
CREATE TABLE IF NOT EXISTS commute_cache (listing_id TEXT, place TEXT, mode TEXT, minutes REAL, estimate INTEGER, PRIMARY KEY (listing_id, place, mode));
CREATE TABLE IF NOT EXISTS geocode_cache (query TEXT PRIMARY KEY, lat REAL, lon REAL);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def data_dir() -> Path:
    d = Path(os.environ.get("DATA_DIR", "./data"))
    return d if d.is_absolute() else ROOT / d


def db_path() -> Path:
    """DB_PATH if set, else real data (app.db), else the fixture build (test.db)."""
    if os.environ.get("DB_PATH"):
        return Path(os.environ["DB_PATH"])
    app = data_dir() / "app.db"
    return app if app.exists() else data_dir() / "test.db"


def collection_name() -> str:
    return "listings_" + db_path().stem


def ensure_db() -> bool:
    """Make sure a database exists, building it from the committed fixtures if needed."""
    path = db_path()
    if not path.exists():
        try:
            from data.scripts.build_db import build
            build(fixture=True)
        except Exception as e:  # e.g. Docker image without the fixtures
            print(f"[db] no database at {path} and fixture build failed: {e}")
            return False
    with connect() as c:
        c.executescript(APP_SCHEMA)
    return True


@contextmanager
def connect(path: Path | None = None):
    c = sqlite3.connect(str(path or db_path()), timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    try:
        yield c
        c.commit()
    finally:
        c.close()


def row_to_listing(row) -> dict:
    d = {k: row[k] for k in LISTING_COLS}
    for k in JSON_COLS:
        d[k] = json.loads(d[k]) if d[k] else ([] if k != "dup_info" else {})
    d["injection_flag"] = bool(d["injection_flag"])
    return d


def get_listings(ids: list[str]) -> list[dict]:
    if not ids:
        return []
    with connect() as c:
        rows = c.execute(f"SELECT * FROM listings WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall()
    by_id = {r["id"]: row_to_listing(r) for r in rows}
    return [by_id[i] for i in ids if i in by_id]


def get_median(zip_code: str | None, beds: int) -> float | None:
    """ZIP + beds median, falling back to the citywide median for that bedroom count."""
    with connect() as c:
        row = c.execute("SELECT median, n FROM medians WHERE zip=? AND beds=?", (zip_code, beds)).fetchone()
        if not row or row["n"] < 3:
            row = c.execute("SELECT median, n FROM medians WHERE zip='*' AND beds=?", (beds,)).fetchone()
    return row["median"] if row else None


# ---- sessions, messages, profile, events ----

def touch_session(sid: str):
    with connect() as c:
        c.execute("INSERT OR IGNORE INTO sessions (id, created_at) VALUES (?, ?)", (sid, now()))


def add_message(sid: str, role: str, content: str):
    with connect() as c:
        c.execute("INSERT INTO messages (session_id, role, content, ts) VALUES (?,?,?,?)", (sid, role, content, now()))


def recent_messages(sid: str, n: int = 8) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT role, content, ts FROM messages WHERE session_id=? ORDER BY id DESC LIMIT ?", (sid, n)).fetchall()
    return [dict(r) for r in reversed(rows)]


def all_messages(sid: str) -> list[dict]:
    with connect() as c:
        return [dict(r) for r in c.execute("SELECT role, content, ts FROM messages WHERE session_id=? ORDER BY id", (sid,))]


def load_profile(sid: str) -> dict:
    with connect() as c:
        row = c.execute("SELECT filters, importance FROM profile WHERE session_id=?", (sid,)).fetchone()
    if not row:
        return {}
    f = json.loads(row["filters"] or "{}")
    f["importance"] = json.loads(row["importance"] or "{}")
    return f


def save_profile(sid: str, filters: dict):
    f = dict(filters)
    importance = f.pop("importance", {}) or {}
    with connect() as c:
        c.execute("INSERT INTO profile (session_id, filters, importance, updated_at) VALUES (?,?,?,?) "
                  "ON CONFLICT(session_id) DO UPDATE SET filters=excluded.filters, importance=excluded.importance, updated_at=excluded.updated_at",
                  (sid, json.dumps(f), json.dumps(importance), now()))


def save_results(sid: str, results: list[dict], flagged: list[dict]):
    with connect() as c:
        c.execute("UPDATE sessions SET last_results=?, last_flagged=? WHERE id=?", (json.dumps(results), json.dumps(flagged), sid))


def load_results(sid: str) -> tuple[list[dict], list[dict]]:
    with connect() as c:
        row = c.execute("SELECT last_results, last_flagged FROM sessions WHERE id=?", (sid,)).fetchone()
    if not row:
        return [], []
    return json.loads(row["last_results"] or "[]"), json.loads(row["last_flagged"] or "[]")


def add_event(sid: str, node: str, summary: str, status: str = "ok", ms: int = 0) -> dict:
    ev = {"ts": now(), "node": node, "summary": summary[:300], "status": status, "ms": int(ms)}
    with connect() as c:
        ev["id"] = c.execute("INSERT INTO events (session_id, ts, node, summary, status, ms) VALUES (?,?,?,?,?,?)",
                             (sid, ev["ts"], node, ev["summary"], status, ev["ms"])).lastrowid
    return ev


def get_events(sid: str, after: int = 0, limit: int = 300) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT id, ts, node, summary, status, ms FROM events WHERE session_id=? AND id>? ORDER BY id DESC LIMIT ?",
                         (sid, after, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]
