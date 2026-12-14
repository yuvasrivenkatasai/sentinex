"""SQLite helpers (no ORM needed)."""
import sqlite3
from datetime import datetime
from config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    phone TEXT,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS devices(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    device_no TEXT NOT NULL UNIQUE,
    label TEXT,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    last_seen TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS detections(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_no TEXT NOT NULL,
    species TEXT NOT NULL,
    confidence REAL NOT NULL,
    image TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_det_dev ON detections(device_no, created_at);
CREATE TABLE IF NOT EXISTS messages(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT, email TEXT, subject TEXT, message TEXT,
    created_at TEXT NOT NULL
);
"""


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with connect() as con:
        con.executescript(SCHEMA)
        cols = {r["name"] for r in con.execute("PRAGMA table_info(users)")}
        for col in ("telegram_chat_id", "telegram_code"):          # lightweight migration
            if col not in cols:
                con.execute(f"ALTER TABLE users ADD COLUMN {col} TEXT")


def query(sql, args=(), one=False):
    con = connect()
    try:
        rows = con.execute(sql, args).fetchall()
    finally:
        con.close()
    return (rows[0] if rows else None) if one else rows


def execute(sql, args=()):
    con = connect()
    try:
        cur = con.execute(sql, args)
        con.commit()
        return cur.lastrowid
    finally:
        con.close()
