import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend import accounts, main
from backend.db import MIGRATIONS, connect, migrate
from backend.importer import Importer
from backend.tests.conftest import CURRY
from backend.tests.test_import import ANSWER, claude
from backend.web import FetchError

PASSWORD = "a long password"


@pytest.fixture
def join(app, client):
    """Makes an account that the manager agreed to, and returns its browser."""

    def make(name, **change):
        browser = TestClient(app, base_url="https://testserver")
        body = {"name": name, "password": PASSWORD}
        assert browser.post("/api/auth/register", json=body).status_code == 202
        user_id = client.get("/api/notices").json()["requests"][-1]["id"]
        assert client.patch(f"/api/accounts/{user_id}", json={"active": True} | change).status_code == 200
        assert browser.post("/api/auth/login", json=body).status_code == 200
        browser.user_id = user_id
        return browser

    return make


@pytest.fixture
def ai(app):
    """An AI that always answers with the same recipe."""
    app.state.reader = claude(ANSWER)
    app.state.importer = Importer(app.state.settings, app.state.reader)


def add_text(browser, text="pasta"):
    answer = browser.post("/api/imports", json={"text": text})
    if answer.status_code != 202:
        return answer.json()["detail"]
    for _ in range(200):
        job = browser.get(f"/api/imports/{answer.json()['id']}").json()
        if job["status"] != "working":
            return job["error"] or job["status"]
        time.sleep(0.02)


def titles(browser):
    return [r["title"] for r in browser.get("/api/recipes").json()]


def everyone(browser):
    return {r["title"]: bool(r["in_book"]) for r in browser.get("/api/recipes/everyone").json()}


# --- Joining ---


def test_new_account_waits_for_the_manager(app, client):
    browser = TestClient(app, base_url="https://testserver")
    body = {"name": "Oma", "password": PASSWORD}
    assert browser.post("/api/auth/register", json=body).status_code == 202
    assert browser.post("/api/auth/register", json=body | {"name": "OMA"}).status_code == 409
    assert browser.post("/api/auth/login", json=body).json()["detail"] == "waiting_for_approval"
    # Only someone who knows the password hears that it is waiting.
    wrong = browser.post("/api/auth/login", json=body | {"password": "x"})
    assert wrong.json()["detail"] == "wrong_password"
    assert browser.get("/api/recipes").status_code == 401

    notices = client.get("/api/notices").json()
    assert notices["manager"] and [r["name"] for r in notices["requests"]] == ["Oma"]
    client.patch(f"/api/accounts/{notices['requests'][0]['id']}", json={"active": True})
    assert browser.post("/api/auth/login", json=body).status_code == 200
    assert client.get("/api/notices").json()["requests"] == []


def test_turned_down(app, client):
    browser = TestClient(app, base_url="https://testserver")
    browser.post("/api/auth/register", json={"name": "Spam", "password": PASSWORD})
    user_id = client.get("/api/notices").json()["requests"][0]["id"]
    client.delete(f"/api/accounts/{user_id}")
    assert browser.post("/api/auth/login", json={"name": "Spam", "password": PASSWORD}).status_code == 401


def test_requests_are_limited(app, client):
    browser = TestClient(app, base_url="https://testserver")
    codes = [
        browser.post("/api/auth/register", json={"name": f"n{i}", "password": PASSWORD}).status_code
        for i in range(6)
    ]
    assert codes == [202] * 5 + [429]


def test_members_manage_nothing(client, join):
    oma = join("Oma")
    assert oma.get("/api/notices").json() == {"manager": False, "requests": []}
    assert oma.get("/api/accounts").status_code == 403
    assert oma.patch("/api/accounts/1", json={"token_limit": 1}).status_code == 403
    assert oma.delete("/api/accounts/1").status_code == 403
    assert oma.post("/api/receipts/linked/5/skip").status_code == 403
    body = {"items": [{"name": "Melk", "qty": 1, "unit": "pcs"}], "receipt": "5"}
    assert oma.post("/api/inventory", json=body).status_code == 403
    assert client.delete("/api/accounts/1").status_code == 422  # not the manager's own


def test_only_the_manager_sees_receipts_from_the_other_app(app, client, join):
    app.state.settings.maanbegroting_url = "http://budget:8000"
    app.state.settings.maanbegroting_token = SecretStr("t" * 32)
    receipt = {"id": 5, "date": "2026-12-20", "shop": "AH", "items": [{"name": "MELK", "quantity": 1}]}
    app.state.link_transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"receipts": [receipt]})
    )
    assert len(client.get("/api/receipts/linked").json()["receipts"]) == 1
    assert join("Oma").get("/api/receipts/linked").json() == {"status": "off", "receipts": []}


def test_change_name_and_password(app, client, join):
    oma = join("Oma")
    assert oma.patch("/api/settings", json={"name": "karst"}).status_code == 409
    assert oma.patch("/api/settings", json={"name": "Oma Riet"}).json()["name"] == "Oma Riet"
    other = TestClient(app, base_url="https://testserver")
    other.post("/api/auth/login", json={"name": "Oma Riet", "password": PASSWORD})
    url, new = "/api/settings/password", "something else"
    assert oma.post(url, json={"current": "wrong", "new": new}).status_code == 403
    assert oma.post(url, json={"current": PASSWORD, "new": new}).status_code == 200
    assert oma.get("/api/recipes").status_code == 200
    assert other.get("/api/recipes").status_code == 401  # logged out everywhere else

    client.patch(f"/api/accounts/{oma.user_id}", json={"password": "forgotten it"})
    assert oma.get("/api/recipes").status_code == 401
    login = {"name": "Oma Riet", "password": "forgotten it"}
    assert oma.post("/api/auth/login", json=login).status_code == 200


# --- Recipe books ---


def test_everyone_has_a_book_of_their_own(client, curry, join):
    oma = join("Oma")
    assert titles(oma) == []
    assert everyone(oma) == {"Kipcurry": False}
    assert everyone(client) == {"Kipcurry": True}
    oma.put(f"/api/book/{curry['id']}")
    oma.patch(f"/api/recipes/{curry['id']}", json={"pinned": True})
    assert everyone(oma) == {"Kipcurry": True}
    assert oma.get("/api/recipes").json()[0]["pinned"] == 1
    assert client.get("/api/recipes").json()[0]["pinned"] == 0
    client.delete(f"/api/book/{curry['id']}")
    assert (titles(client), titles(oma)) == ([], ["Kipcurry"])
    assert everyone(client) == {"Kipcurry": False}


def test_editing_someone_elses_recipe_makes_an_own_version(client, curry, join):
    oma = join("Oma")
    oma.patch(f"/api/recipes/{curry['id']}", json={"pinned": True})
    mine = oma.put(f"/api/recipes/{curry['id']}", json=CURRY | {"title": "Oma's curry"}).json()
    assert mine["id"] != curry["id"] and mine["pinned"] and mine["can_edit"]
    assert (titles(oma), titles(client)) == (["Oma's curry"], ["Kipcurry"])
    assert everyone(oma) == {"Kipcurry": True}  # greyed out: she has a version of it
    assert oma.delete(f"/api/recipes/{curry['id']}").status_code == 403
    assert oma.patch(f"/api/recipes/{curry['id']}", json={"needs_check": False}).status_code == 403

    # Her version stays when the first one goes, and everyone can find it then.
    client.delete(f"/api/recipes/{curry['id']}")
    assert (titles(oma), titles(client)) == (["Oma's curry"], [])
    assert everyone(client) == {"Oma's curry": False}


def test_recipes_stay_when_an_account_goes(client, join):
    oma = join("Oma")
    oma.post("/api/recipes", json=CURRY)
    client.delete(f"/api/accounts/{oma.user_id}")
    assert oma.get("/api/recipes").status_code == 401
    assert client.get("/api/recipes/everyone").json()[0]["added_by"] is None


# --- Kitchens ---


def test_kitchens_are_separate_until_shared(client, curry, join):
    def stock(browser):
        return sorted(i["name"] for i in browser.get("/api/inventory").json())

    def add(browser, name):
        body = {"items": [{"name": name, "qty": 100, "unit": "g"}]}
        assert browser.post("/api/inventory", json=body).status_code == 201

    oma = join("Oma")
    add(client, "Rijst")
    add(oma, "Thee")
    plan = {"recipe_id": curry["id"], "cook_date": "2099-01-05"}
    plan["meals"] = [{"date": "2099-01-05", "servings": 2}]
    batch = client.post("/api/plan", json=plan).json()
    week = {"week": "2099-01-05"}
    span = {"start": "2099-01-05", "end": "2099-01-11"}
    client.post("/api/shopping/extra", json=week | {"name": "Koffie"})
    assert (stock(client), stock(oma)) == (["Rijst"], ["Thee"])
    assert oma.get("/api/plan", params=span).json() == []
    assert oma.get("/api/shopping", params=week).json()["items"] == []

    # Knowing a number is not enough to reach something in another kitchen.
    row = client.get("/api/inventory").json()[0]["id"]
    assert oma.patch(f"/api/inventory/{row}", json={"qty": 0}).status_code == 404
    oma.delete(f"/api/inventory/{row}")
    left = {"servings": 2, "left": [{"id": row, "qty": 0}]}
    oma.post(f"/api/recipes/{curry['id']}/done", json=left)
    assert oma.delete(f"/api/plan/{batch['id']}").status_code == 404
    assert oma.put(f"/api/plan/{batch['id']}", json=plan).status_code == 404
    done = {"servings": 2, "batch_id": batch["id"]}
    assert oma.post(f"/api/recipes/{curry['id']}/done", json=done).status_code == 409
    assert stock(client) == ["Rijst"]

    client.patch(f"/api/accounts/{oma.user_id}", json={"kitchen_with": 1})
    assert stock(client) == stock(oma) == ["Rijst", "Thee"]  # hers came along
    assert len(oma.get("/api/plan", params=span).json()) == 1
    assert client.get("/api/accounts").json()[0]["kitchen_with"] == [{"id": oma.user_id, "name": "Oma"}]

    client.patch(f"/api/accounts/{oma.user_id}", json={"kitchen_with": None})
    assert (stock(client), stock(oma)) == (["Rijst", "Thee"], [])


# --- Tokens ---


def test_no_limit_to_begin_with(client, ai, join):
    oma = join("Oma")
    assert [add_text(oma) for _ in range(3)] == ["done"] * 3
    tokens = oma.get("/api/settings").json()["tokens"]
    assert (tokens["limit"], tokens["used"], tokens["left"]) == (None, 3, None)


def test_tokens_run_out_and_refill(client, app, ai, join):
    oma = join("Oma", token_limit=2, token_period="week")
    assert [add_text(oma) for _ in range(3)] == ["done", "done", "no_tokens"]
    assert oma.get("/api/settings").json()["tokens"]["left"] == 0
    assert oma.post("/api/recipes", json=CURRY).status_code == 201  # writing it yourself is free
    assert add_text(client) == "done"  # the manager has no limit
    db = connect(app.state.db_path)
    db.execute("UPDATE token_uses SET at = at - 7 * 86400")
    db.commit()
    db.close()
    assert add_text(oma) == "done"


def test_only_what_the_ai_read_costs_a_token(client, app, ai, join, monkeypatch):
    oma = join("Oma", token_limit=1)
    def fails(*_):
        raise FetchError("not_reachable")

    app.state.reader._transport = httpx.MockTransport(lambda _: httpx.Response(529))
    assert add_text(oma, "geen recept") == "ai_busy"
    monkeypatch.setattr("backend.importer.check_public", lambda url: None)
    monkeypatch.setattr("backend.importer.download", fails)
    job = oma.post("/api/imports", json={"link": "https://x.nl/gone"}).json()
    time.sleep(0.3)
    assert oma.get(f"/api/imports/{job['id']}").json()["error"] == "not_reachable"
    assert oma.get("/api/settings").json()["tokens"]["left"] == 1
    app.state.reader._transport = claude(ANSWER | {"is_recipe": False})._transport
    assert add_text(oma) == "no_recipe"
    assert oma.get("/api/settings").json()["tokens"]["left"] == 0  # this one was read


def test_receipt_without_tokens_is_read_here(client, app, ai, join, monkeypatch):
    oma = join("Oma", token_limit=0)
    seen = []

    def scan(data, is_pdf, reader, language, ocr):
        seen.append(reader)
        return {"items": [{"name": "Melk"}], "warning": None}

    monkeypatch.setattr(main, "scan", scan)
    file = {"file": ("a.png", b"x")}
    assert oma.post("/api/receipts/scan", files=file).json()["warning"] == "no_tokens_receipt"
    assert client.post("/api/receipts/scan", files=file).json()["warning"] is None
    assert seen == [None, app.state.reader]


def test_a_link_that_is_known_costs_nothing(client, curry, app, ai, join):
    db = connect(app.state.db_path)
    db.execute("UPDATE recipes SET source_url = 'https://x.nl/curry'")
    db.commit()
    db.close()
    oma = join("Oma", token_limit=0)
    job = oma.post("/api/imports", json={"link": "https://x.nl/curry"}).json()
    assert (job["status"], job["recipe_id"]) == ("done", curry["id"])
    assert titles(oma) == ["Kipcurry"]


def test_periods():
    now = datetime(2026, 12, 31, 17, tzinfo=ZoneInfo("Europe/Amsterdam"))  # a Thursday
    dates = {k: [str(d.date()) for d in accounts.period(k, now)] for k in ("day", "week", "month")}
    assert dates == {
        "day": ["2026-12-31", "2027-01-01"],
        "week": ["2026-12-28", "2027-01-04"],
        "month": ["2026-12-01", "2027-01-01"],
    }


# --- Upgrading ---


def test_upgrade_keeps_everything(app, settings):
    path = settings.data_dir / "maankeuken.db"
    db = connect(path)
    db.executescript(f"{MIGRATIONS[0]}; PRAGMA user_version = 1;")
    hashed = main.auth._hasher.hash("old password")
    ingredients = json.dumps([{"name": "rijst", "food": "rice", "qty": 100, "unit": "g"}])
    db.executescript(f"""
        INSERT INTO settings VALUES ('password', '{hashed}'), ('language', 'en'), ('household', '4');
        INSERT INTO sessions VALUES ('{main.auth._hash("cookie")}', 9999999999);
        INSERT INTO recipes (id, title, category, servings, pinned, ingredients, steps, prep)
            VALUES (3, 'Old', 'stove', 2, 1, '{ingredients}', '[]', '{{}}'),
                   (4, 'New', 'raw', 2, 0, '[]', '[]', '{{}}');
        INSERT INTO batches VALUES (1, 3, '2099-01-05', 'fresh', NULL);
        INSERT INTO meals VALUES (1, 1, '2099-01-05', 2);
        INSERT INTO inventory (name, food, grp, qty, unit) VALUES ('Thee', 'coffee', 'drink', 1, 'pcs');
        INSERT INTO shopping_ticks VALUES ('2099-01-05', 'rice');
    """)
    db.close()
    with TestClient(app, base_url="https://testserver") as client:
        client.cookies.set("__Host-kitchen", "cookie")  # still logged in
        found = client.get("/api/settings").json()
        assert (found["name"], found["manager"], found["language"], found["household"]) == ("admin", 1, "en", 4)
        assert [(r["title"], r["pinned"]) for r in client.get("/api/recipes").json()] == [("Old", 1), ("New", 0)]
        assert len(client.get("/api/inventory").json()) == 1
        items = client.get("/api/shopping", params={"week": "2099-01-05"}).json()["items"]
        assert [(i["key"], i["ticked"]) for i in items] == [("rice", True)]
        client.post("/api/auth/logout")
        assert client.post("/api/auth/login", json={"name": "admin", "password": "old password"}).status_code == 200
    copy = connect(settings.data_dir / "maankeuken-before-version-2.db")
    assert copy.execute("SELECT count(*) FROM recipes").fetchone()[0] == 2
    copy.close()
    migrate(path)  # nothing left to do
