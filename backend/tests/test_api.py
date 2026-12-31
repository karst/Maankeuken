from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.main import get_today
from backend.tests.conftest import CURRY

MONDAY = date(2026, 12, 28)


@pytest.fixture(autouse=True)
def fixed_day(app):
    app.dependency_overrides[get_today] = lambda: MONDAY


def day(n):
    return (MONDAY + timedelta(days=n)).isoformat()


def plan(client, recipe, cook=0, meals=((0, 2),), mode="fresh"):
    body = {
        "recipe_id": recipe["id"], "cook_date": day(cook), "mode": mode,
        "meals": [{"date": day(d), "servings": s} for d, s in meals],
    }  # fmt: skip
    answer = client.post("/api/plan", json=body)
    assert answer.status_code == 201, answer.text
    return answer.json()


def add(client, name, qty, unit, **more):
    body = {"items": [{"name": name, "qty": qty, "unit": unit}], **more}
    return client.post("/api/inventory", json=body)


def shopping(client, week=0):
    result = client.get("/api/shopping", params={"week": day(week)}).json()
    return {i["key"]: i for i in result["items"]}, result


# --- Login ---


def test_everything_needs_a_login(app):
    with TestClient(app, base_url="https://testserver") as client:
        for path in ("recipes", "inventory", "settings", "shopping?week=2026-12-28", "nothing"):
            assert client.get(f"/api/{path}").status_code == 401


def test_login(client):
    client.post("/api/auth/logout")
    assert client.get("/api/recipes").status_code == 401
    assert client.post("/api/auth/setup", json={"name": "x", "password": "another one!"}).status_code == 409
    assert client.post("/api/auth/login", json={"name": "Karst", "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/login", json={"name": "karst", "password": "correct horse"}).status_code == 200
    assert client.get("/api/recipes").status_code == 200


def test_too_many_attempts(client):
    client.post("/api/auth/logout")
    codes = [client.post("/api/auth/login", json={"name": "nobody", "password": "x"}).status_code for _ in range(7)]
    assert codes == [401] * 6 + [429]


def test_other_sites_cannot_post(client):
    answer = client.post("/api/recipes", json=CURRY, headers={"origin": "https://evil.example"})
    assert answer.status_code == 403


# --- Recipes ---


def test_recipe_life(client, curry):
    assert curry["ingredients"][0]["food"] == "chicken breast"
    assert curry["advice"]["verdict"] == "cook_ahead"
    second = client.post("/api/recipes", json=CURRY | {"title": "Later"}).json()
    client.patch(f"/api/recipes/{curry['id']}", json={"pinned": True})
    assert [r["id"] for r in client.get("/api/recipes").json()] == [curry["id"], second["id"]]
    client.put(f"/api/recipes/{curry['id']}", json=CURRY | {"title": "Beter"})
    assert client.get(f"/api/recipes/{curry['id']}").json()["title"] == "Beter"
    client.delete(f"/api/recipes/{curry['id']}")
    assert client.get(f"/api/recipes/{curry['id']}").status_code == 404


def test_ingredients_as_lines(client):
    body = CURRY | {"ingredients": ["1.5 el olie, om in te bakken", "snufje zout", "3 eieren"]}
    items = client.post("/api/recipes", json=body).json()["ingredients"]
    assert [(i["qty"], i["unit"], i["food"]) for i in items] == [
        (1.5, "el", "oil"), (None, "", "salt"), (3, "", "egg"),
    ]  # fmt: skip


# --- Planning ---


def test_meal_prep_that_waits_too_long_goes_to_the_freezer(client, curry):
    batch = plan(client, curry, meals=[(0, 2), (2, 2), (3, 2)], mode="cooked")
    assert [m["keep"] for m in batch["meals"]] == ["fridge", "fridge", "freezer"]


def test_change_a_planned_recipe(client, curry):
    batch = plan(client, curry)
    url = f"/api/plan/{batch['id']}"
    body = {
        "cook_date": day(1), "mode": "cooked",
        "meals": [{"date": day(1), "servings": 3}, {"date": day(2), "servings": 3}],
    }  # fmt: skip
    changed = client.put(url, json=body).json()
    assert (changed["cook_date"], changed["mode"]) == (day(1), "cooked")
    assert [(m["date"], m["servings"]) for m in changed["meals"]] == [(day(1), 3), (day(2), 3)]
    assert shopping(client)[0]["chicken breast"]["qty"] == 900  # 300 g for 2, now for 6

    wrong = body | {"meals": [{"date": day(0), "servings": 1}]}
    assert client.put(url, json=wrong).status_code == 422
    assert len(client.get("/api/plan", params={"start": day(0), "end": day(6)}).json()[0]["meals"]) == 2

    client.post(f"/api/recipes/{curry['id']}/done", json={"servings": 6, "batch_id": batch["id"]})
    assert client.put(url, json=body).status_code == 409


def test_cannot_eat_before_cooking(client, curry):
    body = {"recipe_id": curry["id"], "cook_date": day(1), "meals": [{"date": day(0), "servings": 1}]}
    assert client.post("/api/plan", json=body).status_code == 422


# --- Shopping ---


def test_list_adds_up_and_subtracts_stock(client, curry):
    plan(client, curry, meals=[(0, 2), (1, 2)], mode="cooked")  # twice the recipe
    add(client, "AH Kipfilet", 250, "g")
    add(client, "Uien", 1000, "g")  # the recipe counts onions, the stock weighs them
    items, result = shopping(client)
    assert items["chicken breast"]["qty"] == 350
    assert items["rice"]["qty"] == 300
    assert items["coconut milk"]["qty"] == 800
    assert "onion" in [i["key"] for i in result["covered"]]
    assert "salt" in [i["key"] for i in result["check"]]


def test_stock_is_not_counted_for_two_weeks(client, curry):
    plan(client, curry)
    plan(client, curry, cook=7, meals=[(7, 2)])
    add(client, "kipfilet", 400, "g")
    assert "chicken breast" not in shopping(client)[0]
    assert shopping(client, 7)[0]["chicken breast"]["qty"] == 200


def test_finished_and_past_meals_are_not_bought(client, curry):
    batch = plan(client, curry)
    client.post(f"/api/recipes/{curry['id']}/done", json={"servings": 2, "batch_id": batch["id"]})
    assert shopping(client)[0] == {}


def test_bought_goes_to_the_inventory(client, curry):
    plan(client, curry)
    client.post("/api/shopping/extra", json={"week": day(0), "name": "Koffie"})
    items, _ = shopping(client)
    extra = next(k for k in items if k.startswith("extra"))
    for key in ("chicken breast", extra):
        client.post("/api/shopping/tick", json={"week": day(0), "key": key, "ticked": True})
    assert client.post("/api/shopping/bought", json={"week": day(0)}).json() == {"count": 2}
    items, _ = shopping(client)
    assert "chicken breast" not in items and extra not in items and "rice" in items
    assert {i["food"] for i in client.get("/api/inventory").json()} == {"chicken breast", "coffee"}


# --- Inventory ---


def test_same_food_is_one_row(client):
    add(client, "Kipfilet", 300, "g")
    add(client, "chicken breast", 2, "pcs")
    rows = client.get("/api/inventory").json()
    assert [(r["name"], r["qty"], r["unit"]) for r in rows] == [("Kipfilet", 640, "g")]
    client.patch(f"/api/inventory/{rows[0]['id']}", json={"qty": 0})
    assert client.get("/api/inventory").json() == []


def test_leftovers_after_cooking(client, curry):
    add(client, "Kipfilet", 500, "g")
    add(client, "Kokosmelk", 200, "ml")
    add(client, "Zout", 500, "g")
    left = client.get(f"/api/recipes/{curry['id']}/leftovers?servings=2").json()
    result = {i["name"]: (i["left"], i["sure"]) for i in left}
    assert result == {"Kipfilet": (200, True), "Kokosmelk": (0, True), "Zout": (500, False)}
    body = {"servings": 2, "left": [{"id": i["id"], "qty": i["left"]} for i in left]}
    client.post(f"/api/recipes/{curry['id']}/done", json=body)
    rows = {r["name"]: r["qty"] for r in client.get("/api/inventory").json()}
    assert rows == {"Kipfilet": 200, "Zout": 500}


def test_receipt_is_only_added_once(client):
    assert add(client, "Melk", 1000, "ml", receipt="7").status_code == 201
    assert add(client, "Melk", 1000, "ml", receipt="7").status_code == 409
    assert client.get("/api/inventory").json()[0]["qty"] == 1000
