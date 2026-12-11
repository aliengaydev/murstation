"""Функціональні тести REST API (сценарії з практичної № 6)."""
from tests.conftest import auth_headers


def test_tc01_login_valid(client):
    auth_headers(client, "user@example.com", "correct_password")
    r = client.post("/api/auth/login", json={"email": "user@example.com", "password": "correct_password"})
    assert r.status_code == 200 and r.json()["token"]


def test_tc02_register_new_user(client):
    r = client.post("/api/auth/register", json={"email": "new@example.com", "password": "password1", "name": "Нова"})
    assert r.status_code == 201
    assert r.json()["user"]["balance"] == 0


def test_tc03_login_wrong_password(client):
    auth_headers(client, "user@example.com", "correct_password")
    r = client.post("/api/auth/login", json={"email": "user@example.com", "password": "wrong"})
    assert r.status_code == 401
    assert r.json()["message"] == "Неправильний email або пароль"


def test_tc04_login_empty_fields(client):
    r = client.post("/api/auth/login", json={"email": "", "password": ""})
    assert r.status_code == 400 and r.json()["error"] == "empty_fields"


def test_tc05_register_existing_email(client):
    auth_headers(client, "dup@example.com")
    r = client.post("/api/auth/register", json={"email": "dup@example.com", "password": "password1", "name": "Дубль"})
    assert r.status_code == 409 and r.json()["error"] == "email_taken"


def test_protected_endpoints_require_token(client):
    for path in ["/api/stations", "/api/history", "/api/me"]:
        assert client.get(path).status_code == 401
    assert client.post("/api/stations/1/feed", json={"portions": 1}).status_code == 401


def test_tc06_full_feeding_flow(client):
    h = auth_headers(client)
    assert client.post("/api/wallet/top-up", json={"amount_uah": 100}, headers=h).json()["balance"] == 10000
    stations = client.get("/api/stations", headers=h).json()
    target = stations[0]
    assert target["is_online"] and target["portions_left"] > 0      # перша станція у списку доступна
    r = client.post(f"/api/stations/{target['id']}/feed", json={"portions": 1}, headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["balance"] == 10000 - target["portion_price"]
    assert body["station"]["food_g"] == target["food_g"] - target["portion_g"]
    hist = client.get("/api/history", headers=h).json()
    assert len(hist) == 1 and hist[0]["station_id"] == target["id"]


def test_tc07_feed_without_money(client):
    h = auth_headers(client)
    r = client.post("/api/stations/1/feed", json={"portions": 1}, headers=h)
    assert r.status_code == 402 and r.json()["error"] == "insufficient_funds"


def test_tc08_feed_empty_station(client):
    h = auth_headers(client)
    client.post("/api/wallet/top-up", json={"amount_uah": 100}, headers=h)
    r = client.post("/api/stations/4/feed", json={"portions": 1}, headers=h)
    assert r.status_code == 409 and r.json()["error"] == "out_of_food"


def test_wrong_types_are_rejected(client):
    h = auth_headers(client)
    r = client.post("/api/wallet/top-up", json={"amount_uah": "сто"}, headers=h)
    assert r.status_code == 422


def test_volunteer_endpoints_forbidden_for_donor(client):
    h = auth_headers(client)
    assert client.get("/api/volunteer/notifications", headers=h).status_code == 403
    assert client.post("/api/volunteer/stations/4/refill", json={}, headers=h).status_code == 403


def test_volunteer_refill_flow(client):
    t = client.post("/api/auth/login", json={"email": "volunteer@murstation.demo", "password": "volunteer123"}).json()["token"]
    h = {"Authorization": "Bearer " + t}
    notes = client.get("/api/volunteer/notifications", headers=h).json()
    assert any(n["station_id"] == 4 for n in notes)
    r = client.post("/api/volunteer/stations/4/refill", json={"comment": ""}, headers=h)
    assert r.json()["food_percent"] == 100
    assert not any(n["station_id"] == 4 for n in client.get("/api/volunteer/notifications", headers=h).json())


def test_index_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "МурСтанція" in r.text
