import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import services as svc  # noqa: E402
from app.db import connect, init_db  # noqa: E402
from app.main import create_app  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = connect(str(tmp_path / "test.db"))
    init_db(c)
    yield c
    c.close()


@pytest.fixture
def donor(conn):
    return svc.register(conn, "olena@example.com", "password1", "Олена")


@pytest.fixture
def volunteer(conn):
    token = svc.login(conn, "volunteer@murstation.demo", "volunteer123")
    return svc.user_by_token(conn, token)


@pytest.fixture
def client(tmp_path):
    app = create_app(str(tmp_path / "api.db"))
    return TestClient(app)


def auth_headers(client, email="api@example.com", password="password1", name="Тест"):
    r = client.post("/api/auth/register", json={"email": email, "password": password, "name": name})
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}
