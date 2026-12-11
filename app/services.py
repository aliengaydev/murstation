"""Бізнес-логіка МурСтанції. Функції приймають з'єднання з БД і не залежать від HTTP."""
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.db import iso, transaction, utcnow
from app.security import hash_password, new_token, verify_password

KYIV = ZoneInfo("Europe/Kyiv")
LOW_FOOD_PERCENT = 20
MAX_PORTIONS_PER_ORDER = 3
MIN_TOP_UP, MAX_TOP_UP = 1000, 500000  # 10–5000 грн у копійках
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class DomainError(Exception):
    """Очікувана помилка бізнес-логіки з кодом і зрозумілим повідомленням."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


# ---------------- AuthService ----------------
def register(conn: sqlite3.Connection, email: str, password: str, name: str) -> dict:
    email = (email or "").strip().lower()
    name = (name or "").strip()
    if not EMAIL_RE.match(email):
        raise DomainError("invalid_email", "Некоректний формат email")
    if len(password or "") < 8:
        raise DomainError("weak_password", "Пароль має містити щонайменше 8 символів")
    if not 1 <= len(name) <= 60:
        raise DomainError("invalid_name", "Ім'я має містити від 1 до 60 символів")
    if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
        raise DomainError("email_taken", "Користувач з таким email уже існує", 409)
    try:
        with transaction(conn):
            uid = conn.execute(
                "INSERT INTO users(email, password_hash, name, role, created_at) VALUES (?,?,?,?,?)",
                (email, hash_password(password), name, "donor", iso(utcnow()))).lastrowid
            conn.execute("INSERT INTO wallets(user_id, balance) VALUES (?, 0)", (uid,))
    except sqlite3.IntegrityError:
        # паралельна реєстрація з тим самим email між перевіркою і вставкою
        raise DomainError("email_taken", "Користувач з таким email уже існує", 409)
    return get_user(conn, uid)


def login(conn: sqlite3.Connection, email: str, password: str) -> str:
    email = (email or "").strip().lower()
    if not email or not password:
        raise DomainError("empty_fields", "Введіть email і пароль")
    row = conn.execute("SELECT id, password_hash FROM users WHERE email = ?", (email,)).fetchone()
    if not row or not verify_password(password, row["password_hash"]):
        raise DomainError("invalid_credentials", "Неправильний email або пароль", 401)
    token = new_token()
    conn.execute("INSERT INTO sessions(token, user_id, created_at) VALUES (?,?,?)", (token, row["id"], iso(utcnow())))
    return token


def logout(conn: sqlite3.Connection, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


SESSION_TTL = timedelta(days=30)


def user_by_token(conn: sqlite3.Connection, token: str):
    row = conn.execute("SELECT user_id, created_at FROM sessions WHERE token = ?", (token or "",)).fetchone()
    if not row:
        return None
    created = datetime.strptime(row["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    if utcnow() - created > SESSION_TTL:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))   # прострочена сесія
        return None
    return get_user(conn, row["user_id"])


def get_user(conn: sqlite3.Connection, user_id: int) -> dict:
    row = conn.execute(
        "SELECT u.id, u.email, u.name, u.role, w.balance FROM users u JOIN wallets w ON w.user_id = u.id WHERE u.id = ?",
        (user_id,)).fetchone()
    return dict(row) if row else None


# ---------------- Stations ----------------
def _today_start_utc() -> str:
    local_midnight = datetime.now(KYIV).replace(hour=0, minute=0, second=0, microsecond=0)
    return iso(local_midnight)


def _station_dict(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    s = dict(row)
    s["food_percent"] = s["food_g"] * 100 // s["capacity_g"]
    s["portions_left"] = s["food_g"] // s["portion_g"]
    s["is_online"] = bool(s["is_online"])
    last = conn.execute("SELECT MAX(created_at) FROM feedings WHERE station_id = ? AND status = 'done'",
                        (s["id"],)).fetchone()[0]
    s["last_fed_at"] = last
    s["feedings_today"] = feedings_today(conn, s["id"])
    s["cats"] = [dict(c) for c in conn.execute(
        "SELECT id, nickname, description, color, is_sterilized FROM cats WHERE station_id = ? ORDER BY id", (s["id"],))]
    return s


def feedings_today(conn: sqlite3.Connection, station_id: int) -> int:
    return conn.execute(
        "SELECT COALESCE(SUM(portions), 0) FROM feedings WHERE station_id = ? AND status = 'done' AND created_at >= ?",
        (station_id, _today_start_utc())).fetchone()[0]


def list_stations(conn: sqlite3.Connection, sort: str = "hungry") -> list:
    stations = [_station_dict(conn, r) for r in conn.execute("SELECT * FROM stations")]
    if sort == "hungry":
        # спершу станції, де можна нагодувати зараз; серед них — ті, кого найдовше не годували.
        # Офлайн і порожні станції — в кінці: користувач не зможе там нічого зробити.
        stations.sort(key=lambda s: (not s["is_online"] or s["portions_left"] == 0, s["last_fed_at"] or ""))
    elif sort == "name":
        stations.sort(key=lambda s: s["name"])
    return stations


def get_station(conn: sqlite3.Connection, station_id: int) -> dict:
    row = conn.execute("SELECT * FROM stations WHERE id = ?", (station_id,)).fetchone()
    if not row:
        raise DomainError("station_not_found", "Станцію не знайдено", 404)
    return _station_dict(conn, row)


# ---------------- WalletService ----------------
def top_up(conn: sqlite3.Connection, user_id: int, amount: int) -> dict:
    """Тестове поповнення (у прототипі без реального платіжного провайдера)."""
    if not isinstance(amount, int) or not MIN_TOP_UP <= amount <= MAX_TOP_UP:
        raise DomainError("invalid_amount", "Сума поповнення має бути від 10 до 5000 грн")
    with transaction(conn):
        conn.execute("UPDATE wallets SET balance = balance + ? WHERE user_id = ?", (amount, user_id))
        conn.execute("INSERT INTO payments(user_id, amount, type, provider_ref, created_at) VALUES (?,?,?,?,?)",
                     (user_id, amount, "top_up", "demo-" + new_token()[:10], iso(utcnow())))
    return get_user(conn, user_id)


# ---------------- FeedingService ----------------
def feed(conn: sqlite3.Connection, user_id: int, station_id: int, portions: int = 1) -> dict:
    """Оплатити й видати порцію(ї) корму. Або все відбувається, або нічого (одна транзакція)."""
    if not isinstance(portions, int) or not 1 <= portions <= MAX_PORTIONS_PER_ORDER:
        raise DomainError("invalid_portions", f"Можна замовити від 1 до {MAX_PORTIONS_PER_ORDER} порцій")
    with transaction(conn):
        st = conn.execute("SELECT * FROM stations WHERE id = ?", (station_id,)).fetchone()
        if not st:
            raise DomainError("station_not_found", "Станцію не знайдено", 404)
        if not st["is_online"]:
            raise DomainError("station_offline", "Станція зараз офлайн — спробуйте пізніше", 409)
        need_g = st["portion_g"] * portions
        if st["food_g"] < need_g:
            raise DomainError("out_of_food", "У станції закінчився корм — волонтера вже сповіщено", 409)
        if feedings_today(conn, station_id) + portions > st["daily_limit"]:
            raise DomainError("daily_limit", "Добовий ліміт порцій для цієї станції вичерпано — котів уже нагодували", 409)
        price = st["portion_price"] * portions
        balance = conn.execute("SELECT balance FROM wallets WHERE user_id = ?", (user_id,)).fetchone()["balance"]
        if balance < price:
            raise DomainError("insufficient_funds", "Недостатньо коштів на балансі — поповніть гаманець", 402)

        now = iso(utcnow())
        conn.execute("UPDATE wallets SET balance = balance - ? WHERE user_id = ?", (price, user_id))
        pay_id = conn.execute(
            "INSERT INTO payments(user_id, amount, type, provider_ref, created_at) VALUES (?,?,?,?,?)",
            (user_id, -price, "charge", "wallet", now)).lastrowid
        # емуляція годівниці: дозатор видає корм — рівень зменшується
        new_food = st["food_g"] - need_g
        conn.execute("UPDATE stations SET food_g = ? WHERE id = ?", (new_food, station_id))
        feeding_id = conn.execute(
            "INSERT INTO feedings(user_id, station_id, payment_id, portions, status, created_at) VALUES (?,?,?,?,?,?)",
            (user_id, station_id, pay_id, portions, "done", now)).lastrowid
        _notify_if_low(conn, st["id"], st["name"], new_food, st["capacity_g"])
    return {"feeding_id": feeding_id, "portions": portions, "charged": price,
            "station": get_station(conn, station_id), "user": get_user(conn, user_id)}


def _notify_if_low(conn, station_id, name, food_g, capacity_g):
    percent = food_g * 100 // capacity_g
    if percent < LOW_FOOD_PERCENT:
        open_exists = conn.execute(
            "SELECT 1 FROM notifications WHERE station_id = ? AND is_resolved = 0", (station_id,)).fetchone()
        if not open_exists:
            conn.execute("INSERT INTO notifications(station_id, message, created_at) VALUES (?,?,?)",
                         (station_id, f"{name}: рівень корму {percent}% — потрібно досипати", iso(utcnow())))


def history(conn: sqlite3.Connection, user_id: int, limit: int = 50) -> list:
    rows = conn.execute(
        "SELECT f.id, f.portions, f.status, f.created_at, s.name AS station_name, s.id AS station_id, -p.amount AS charged "
        "FROM feedings f JOIN stations s ON s.id = f.station_id JOIN payments p ON p.id = f.payment_id "
        "WHERE f.user_id = ? ORDER BY f.created_at DESC, f.id DESC LIMIT ?", (user_id, limit))
    return [dict(r) for r in rows]


# ---------------- VolunteerService ----------------
def _require_volunteer(user: dict):
    if user["role"] != "volunteer":
        raise DomainError("forbidden", "Доступно лише волонтерам", 403)


def notifications(conn: sqlite3.Connection, user: dict) -> list:
    _require_volunteer(user)
    rows = conn.execute(
        "SELECT n.* FROM notifications n JOIN volunteer_stations vs ON vs.station_id = n.station_id "
        "WHERE vs.user_id = ? AND n.is_resolved = 0 ORDER BY n.created_at DESC", (user["id"],))
    return [dict(r) for r in rows]


def refill(conn: sqlite3.Connection, user: dict, station_id: int, comment: str = "") -> dict:
    _require_volunteer(user)
    if not conn.execute("SELECT 1 FROM volunteer_stations WHERE user_id = ? AND station_id = ?",
                        (user["id"], station_id)).fetchone():
        raise DomainError("not_assigned", "Ця станція не закріплена за вами", 403)
    with transaction(conn):
        st = conn.execute("SELECT capacity_g, food_g FROM stations WHERE id = ?", (station_id,)).fetchone()
        added = st["capacity_g"] - st["food_g"]
        conn.execute("UPDATE stations SET food_g = capacity_g WHERE id = ?", (station_id,))
        conn.execute("INSERT INTO maintenance_records(user_id, station_id, food_added_g, comment, created_at) "
                     "VALUES (?,?,?,?,?)", (user["id"], station_id, added, (comment or "")[:200], iso(utcnow())))
        conn.execute("UPDATE notifications SET is_resolved = 1 WHERE station_id = ? AND is_resolved = 0", (station_id,))
    return get_station(conn, station_id)


def maintenance_log(conn: sqlite3.Connection, user: dict) -> list:
    _require_volunteer(user)
    rows = conn.execute(
        "SELECT m.*, s.name AS station_name FROM maintenance_records m JOIN stations s ON s.id = m.station_id "
        "WHERE m.user_id = ? ORDER BY m.created_at DESC LIMIT 30", (user["id"],))
    return [dict(r) for r in rows]
