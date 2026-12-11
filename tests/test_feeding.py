"""Юніт-тести FeedingService.feed(), WalletService.top_up(), сповіщень і списку станцій."""
import pytest

from app import services as svc

PODILSKA, LUKIANIVKA, OBOLON, POZNIAKY, TATARKA = 1, 2, 3, 4, 5


def balance(conn, uid):
    return conn.execute("SELECT balance FROM wallets WHERE user_id = ?", (uid,)).fetchone()[0]


def food(conn, sid):
    return conn.execute("SELECT food_g FROM stations WHERE id = ?", (sid,)).fetchone()[0]


def test_top_up_increases_balance(conn, donor):
    svc.top_up(conn, donor["id"], 10000)
    assert balance(conn, donor["id"]) == 10000


@pytest.mark.parametrize("amount", [0, 999, 500001, -100])
def test_top_up_rejects_out_of_range(conn, donor, amount):
    with pytest.raises(svc.DomainError) as e:
        svc.top_up(conn, donor["id"], amount)
    assert e.value.code == "invalid_amount"
    assert balance(conn, donor["id"]) == 0


def test_feed_success_charges_and_dispenses(conn, donor):
    svc.top_up(conn, donor["id"], 10000)
    before = food(conn, PODILSKA)
    r = svc.feed(conn, donor["id"], PODILSKA, 2)
    assert r["charged"] == 5000                         # 2 × 25 грн
    assert balance(conn, donor["id"]) == 5000
    assert food(conn, PODILSKA) == before - 80          # 2 × 40 г
    hist = svc.history(conn, donor["id"])
    assert hist[0]["station_id"] == PODILSKA and hist[0]["portions"] == 2


def test_feed_insufficient_funds_changes_nothing(conn, donor):
    svc.top_up(conn, donor["id"], 1000)                 # 10 грн < 25 грн
    before = food(conn, PODILSKA)
    with pytest.raises(svc.DomainError) as e:
        svc.feed(conn, donor["id"], PODILSKA, 1)
    assert e.value.code == "insufficient_funds"
    assert balance(conn, donor["id"]) == 1000
    assert food(conn, PODILSKA) == before
    assert svc.history(conn, donor["id"]) == []


def test_feed_exact_balance_allowed(conn, donor):
    svc.top_up(conn, donor["id"], 2500)
    svc.feed(conn, donor["id"], PODILSKA, 1)
    assert balance(conn, donor["id"]) == 0


def test_feed_empty_station(conn, donor):
    svc.top_up(conn, donor["id"], 10000)
    with pytest.raises(svc.DomainError) as e:
        svc.feed(conn, donor["id"], POZNIAKY, 1)
    assert e.value.code == "out_of_food"
    assert balance(conn, donor["id"]) == 10000


def test_feed_offline_station(conn, donor):
    svc.top_up(conn, donor["id"], 10000)
    with pytest.raises(svc.DomainError) as e:
        svc.feed(conn, donor["id"], TATARKA, 1)
    assert e.value.code == "station_offline"


@pytest.mark.parametrize("portions", [0, 4, -1])
def test_feed_invalid_portions(conn, donor, portions):
    with pytest.raises(svc.DomainError) as e:
        svc.feed(conn, donor["id"], PODILSKA, portions)
    assert e.value.code == "invalid_portions"


def test_feed_unknown_station(conn, donor):
    with pytest.raises(svc.DomainError) as e:
        svc.feed(conn, donor["id"], 999, 1)
    assert e.value.code == "station_not_found"


def test_daily_limit_boundary(conn, donor):
    # ліміт рахуємо від фактичної кількості порцій за сьогодні (у seed можуть бути годування)
    already = svc.feedings_today(conn, OBOLON)
    conn.execute("UPDATE stations SET daily_limit = ? WHERE id = ?", (already + 3, OBOLON))
    svc.top_up(conn, donor["id"], 50000)
    svc.feed(conn, donor["id"], OBOLON, 2)
    svc.feed(conn, donor["id"], OBOLON, 1)              # рівно ліміт — дозволено
    with pytest.raises(svc.DomainError) as e:
        svc.feed(conn, donor["id"], OBOLON, 1)          # ліміт + 1 — заборонено
    assert e.value.code == "daily_limit"


def test_last_portion_can_be_dispensed(conn, donor):
    conn.execute("UPDATE stations SET food_g = 40 WHERE id = ?", (PODILSKA,))
    svc.top_up(conn, donor["id"], 10000)
    svc.feed(conn, donor["id"], PODILSKA, 1)
    assert food(conn, PODILSKA) == 0
    with pytest.raises(svc.DomainError):
        svc.feed(conn, donor["id"], PODILSKA, 1)


def open_notes(conn, sid):
    return conn.execute("SELECT COUNT(*) FROM notifications WHERE station_id = ? AND is_resolved = 0", (sid,)).fetchone()[0]


def test_low_food_notification_created_once(conn, donor):
    # 4000 г місткість; 840 г = 21% → після 1 порції 800 г = 20% (ще не «нижче 20%»)
    conn.execute("UPDATE stations SET food_g = 840 WHERE id = ?", (PODILSKA,))
    svc.top_up(conn, donor["id"], 50000)
    svc.feed(conn, donor["id"], PODILSKA, 1)
    assert open_notes(conn, PODILSKA) == 0
    svc.feed(conn, donor["id"], PODILSKA, 1)            # 760 г = 19% → сповіщення
    assert open_notes(conn, PODILSKA) == 1
    svc.feed(conn, donor["id"], PODILSKA, 1)            # повторно не дублюємо
    assert open_notes(conn, PODILSKA) == 1


def test_volunteer_refill_resolves_notifications(conn, volunteer):
    assert open_notes(conn, POZNIAKY) == 1              # seed: «Позняки» порожня
    assert any(n["station_id"] == POZNIAKY for n in svc.notifications(conn, volunteer))
    st = svc.refill(conn, volunteer, POZNIAKY, "досипав 4 кг")
    assert st["food_percent"] == 100
    assert open_notes(conn, POZNIAKY) == 0
    log = svc.maintenance_log(conn, volunteer)
    assert log[0]["station_id"] == POZNIAKY and log[0]["food_added_g"] == 4000


def test_donor_cannot_use_volunteer_functions(conn, donor):
    with pytest.raises(svc.DomainError) as e:
        svc.refill(conn, donor, POZNIAKY)
    assert e.value.code == "forbidden"


def test_hungry_sort_puts_unfeedable_stations_last(conn):
    """Користувач обирає станцію зі списку «Найдовше не годували»: нагорі мають бути ті,
    кого можна нагодувати зараз. Офлайн і порожні станції — в кінці списку."""
    ids = [s["id"] for s in svc.list_stations(conn, "hungry")]
    assert set(ids[-2:]) == {POZNIAKY, TATARKA}
    assert ids[0] == LUKIANIVKA                        # годували 9 год тому — найдовше серед доступних
