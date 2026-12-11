"""SQLite: підключення, схема та тестові дані (seed)."""
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from app.security import hash_password

DEFAULT_DB = os.environ.get("MURSTATION_DB", os.path.join(os.path.dirname(os.path.dirname(__file__)), "murstation.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('donor', 'volunteer')),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wallets (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    balance INTEGER NOT NULL DEFAULT 0 CHECK (balance >= 0)  -- копійки
);
CREATE TABLE IF NOT EXISTS stations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    address TEXT NOT NULL,
    capacity_g INTEGER NOT NULL,
    food_g INTEGER NOT NULL CHECK (food_g >= 0),
    portion_g INTEGER NOT NULL,
    portion_price INTEGER NOT NULL,       -- копійки
    daily_limit INTEGER NOT NULL,         -- порцій на добу
    is_online INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS cats (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    station_id INTEGER NOT NULL REFERENCES stations(id),
    nickname TEXT NOT NULL,
    description TEXT NOT NULL,
    color TEXT NOT NULL,
    is_sterilized INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS payments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    amount INTEGER NOT NULL,              -- копійки; + поповнення, - списання
    type TEXT NOT NULL CHECK (type IN ('top_up', 'charge')),
    provider_ref TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    station_id INTEGER NOT NULL REFERENCES stations(id),
    payment_id INTEGER NOT NULL REFERENCES payments(id),
    portions INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('done', 'failed')),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS volunteer_stations (
    user_id INTEGER NOT NULL REFERENCES users(id),
    station_id INTEGER NOT NULL REFERENCES stations(id),
    PRIMARY KEY (user_id, station_id)
);
CREATE TABLE IF NOT EXISTS maintenance_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    station_id INTEGER NOT NULL REFERENCES stations(id),
    food_added_g INTEGER NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    station_id INTEGER NOT NULL REFERENCES stations(id),
    message TEXT NOT NULL,
    is_resolved INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedings_station_time ON feedings(station_id, created_at);
CREATE INDEX IF NOT EXISTS idx_feedings_user ON feedings(user_id, created_at);
"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@contextmanager
def transaction(conn: sqlite3.Connection):
    """Атомарна транзакція з блокуванням на запис: або всі зміни, або жодної."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def connect(path: str = DEFAULT_DB) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)  # autocommit; транзакції явні
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection, seed: bool = True) -> None:
    conn.executescript(SCHEMA)
    if seed and conn.execute("SELECT COUNT(*) FROM stations").fetchone()[0] == 0:
        seed_demo_data(conn)


STATIONS = [
    # name, address, capacity_g, food_g, portion_g, price_kop, daily_limit, online
    ("Станція «Подільська»", "Київ, вул. Верхній Вал, 4 (двір)", 4000, 3100, 40, 2500, 30, 1),
    ("Станція «Лук'янівка»", "Київ, вул. Дегтярівська, 12", 4000, 900, 40, 2500, 30, 1),
    ("Станція «Оболонь»", "Київ, просп. Героїв Сталінграда, 20", 5000, 4600, 50, 3000, 40, 1),
    ("Станція «Позняки»", "Київ, вул. Драгоманова, 31", 4000, 0, 40, 2500, 30, 1),
    ("Станція «Татарка»", "Київ, вул. Ризька, 8", 3000, 2200, 40, 2000, 25, 0),
]

CATS = [
    (1, "Борщик", "Рудий хуліган, завжди перший біля миски", "#E58A3A", 1),
    (1, "Ковбаска", "Трицвітна кицька, обережна з людьми", "#8C6A4F", 1),
    (2, "Сірко", "Великий сірий кіт з обірваним вухом", "#8A8F98", 0),
    (2, "Мася", "Маленька чорна кицька", "#2B2B2B", 1),
    (3, "Пломбір", "Білий пухнастий, любить спати в будиночку", "#E9E6E0", 1),
    (4, "Тигра", "Смугаста, приходить зранку", "#B07A3E", 0),
    (5, "Сметанка", "Біла з плямами, дуже лагідна", "#F1EDE4", 1),
]


def seed_demo_data(conn: sqlite3.Connection) -> None:
    now = utcnow()
    conn.execute("BEGIN")
    try:
        conn.executemany(
            "INSERT INTO stations(name, address, capacity_g, food_g, portion_g, portion_price, daily_limit, is_online) "
            "VALUES (?,?,?,?,?,?,?,?)", STATIONS)
        conn.executemany(
            "INSERT INTO cats(station_id, nickname, description, color, is_sterilized) VALUES (?,?,?,?,?)", CATS)
        cur = conn.execute(
            "INSERT INTO users(email, password_hash, name, role, created_at) VALUES (?,?,?,?,?)",
            ("volunteer@murstation.demo", hash_password("volunteer123"), "Андрій (волонтер)", "volunteer", iso(now)))
        vol_id = cur.lastrowid
        conn.execute("INSERT INTO wallets(user_id, balance) VALUES (?, 0)", (vol_id,))
        conn.executemany("INSERT INTO volunteer_stations(user_id, station_id) VALUES (?, ?)",
                         [(vol_id, s) for s in range(1, len(STATIONS) + 1)])
        # історія годувань від «спільноти», щоб у станцій був різний «час останнього годування»
        cur = conn.execute(
            "INSERT INTO users(email, password_hash, name, role, created_at) VALUES (?,?,?,?,?)",
            ("community@murstation.demo", hash_password("community-demo-only"), "Спільнота", "donor", iso(now)))
        comm_id = cur.lastrowid
        conn.execute("INSERT INTO wallets(user_id, balance) VALUES (?, 0)", (comm_id,))
        for station_id, hours_ago in [(1, 2), (2, 9), (3, 1), (5, 30)]:
            t = iso(now - timedelta(hours=hours_ago))
            price = STATIONS[station_id - 1][5]
            p = conn.execute("INSERT INTO payments(user_id, amount, type, provider_ref, created_at) VALUES (?,?,?,?,?)",
                             (comm_id, -price, "charge", "seed", t)).lastrowid
            conn.execute("INSERT INTO feedings(user_id, station_id, payment_id, portions, status, created_at) "
                         "VALUES (?,?,?,?,?,?)", (comm_id, station_id, p, 1, "done", t))
        # відкриті сповіщення для станцій, де корму вже мало
        for sid, name, cap, food in [(i + 1, s[0], s[2], s[3]) for i, s in enumerate(STATIONS)]:
            if food * 100 < cap * 20:
                conn.execute("INSERT INTO notifications(station_id, message, created_at) VALUES (?,?,?)",
                             (sid, f"{name}: рівень корму {food * 100 // cap}% — потрібно досипати", iso(now)))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
