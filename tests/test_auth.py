"""Юніт-тести AuthService: register(), login()."""
import pytest

from app import services as svc
from app.security import hash_password, verify_password


def test_register_creates_donor_with_empty_wallet(conn):
    user = svc.register(conn, "Olena@Example.com ", "password1", "Олена")
    assert user["email"] == "olena@example.com"   # email нормалізується
    assert user["role"] == "donor"
    assert user["balance"] == 0


def test_register_duplicate_email_rejected(conn, donor):
    with pytest.raises(svc.DomainError) as e:
        svc.register(conn, "OLENA@example.com", "otherpass1", "Інша Олена")
    assert e.value.code == "email_taken"


@pytest.mark.parametrize("email,password,name,code", [
    ("not-an-email", "password1", "Ім'я", "invalid_email"),
    ("a@b.ua", "short", "Ім'я", "weak_password"),
    ("a@b.ua", "password1", "", "invalid_name"),
    ("a@b.ua", "password1", "x" * 61, "invalid_name"),
])
def test_register_validation(conn, email, password, name, code):
    with pytest.raises(svc.DomainError) as e:
        svc.register(conn, email, password, name)
    assert e.value.code == code


def test_login_success_returns_token(conn, donor):
    token = svc.login(conn, "olena@example.com", "password1")
    assert svc.user_by_token(conn, token)["id"] == donor["id"]


def test_login_wrong_password(conn, donor):
    with pytest.raises(svc.DomainError) as e:
        svc.login(conn, "olena@example.com", "wrong-password")
    assert e.value.code == "invalid_credentials"


def test_login_unknown_email_same_error(conn):
    with pytest.raises(svc.DomainError) as e:
        svc.login(conn, "nobody@example.com", "password1")
    assert e.value.code == "invalid_credentials"   # не розкриваємо, чи існує email


def test_login_empty_fields(conn):
    with pytest.raises(svc.DomainError) as e:
        svc.login(conn, "", "")
    assert e.value.code == "empty_fields"


def test_logout_invalidates_token(conn, donor):
    token = svc.login(conn, "olena@example.com", "password1")
    svc.logout(conn, token)
    assert svc.user_by_token(conn, token) is None


def test_password_hash_is_salted_and_verifiable():
    h1, h2 = hash_password("secret123"), hash_password("secret123")
    assert h1 != h2                       # різна сіль
    assert "secret123" not in h1
    assert verify_password("secret123", h1)
    assert not verify_password("secret124", h1)
    assert not verify_password("secret123", "garbage")


class _RaceConn:
    """Імітує гонку: інший запит встиг зареєструвати той самий email між перевіркою і вставкою."""
    def __init__(self, conn):
        self._c = conn

    def execute(self, sql, *args):
        if sql.startswith("SELECT 1 FROM users WHERE email"):
            return self._c.execute("SELECT 1 WHERE 0")       # перевірка «не бачить» дубль
        return self._c.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._c, name)


def test_register_race_returns_domain_error_not_500(conn, donor):
    with pytest.raises(svc.DomainError) as e:
        svc.register(_RaceConn(conn), "olena@example.com", "password1", "Друга Олена")
    assert e.value.code == "email_taken"


def test_expired_session_is_rejected(conn, donor):
    token = svc.login(conn, "olena@example.com", "password1")
    conn.execute("UPDATE sessions SET created_at = '2020-01-01T00:00:00Z' WHERE token = ?", (token,))
    assert svc.user_by_token(conn, token) is None
    assert conn.execute("SELECT COUNT(*) FROM sessions WHERE token = ?", (token,)).fetchone()[0] == 0
