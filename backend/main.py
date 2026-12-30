"""The app: login, recipes, planning, shopping list and inventory."""

import logging
import sqlite3
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx2 as httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from backend import auth, storage
from backend.ai import CATEGORIES, Reader
from backend.config import Settings
from backend.db import as_dict, connect, get_setting, insert, migrate, set_setting, update
from backend.foods import AISLE_OF, find_food, parse_line
from backend.images import BadImage, open_image, store
from backend.importer import Importer, ImportFailed, tidy_ingredient
from backend.receipts import propose, scan
from backend.shopping import add_to_stock, food_of, leftovers, shopping_list, week_start

log = logging.getLogger(__name__)

MAX_BODY = 40 * 1024 * 1024
MAX_FILE = 15 * 1024 * 1024
MAX_PHOTOS = 6
IMPORT_MINUTES_KEPT = 60 * 24 * 7

# --- Shared by the endpoints ------------------------------------------------


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    db = connect(request.app.state.db_path)
    try:
        yield db
        db.commit()
    finally:
        db.close()


Db = Annotated[sqlite3.Connection, Depends(get_db)]
RowId = Annotated[int, PathParam(ge=1, le=2**62)]
Category = Literal[tuple(CATEGORIES)]


def require_login(request: Request, db: Db) -> None:
    if not auth.is_logged_in(db, request.cookies.get(auth.COOKIE)):
        raise HTTPException(401, "unauthorized")


def get_today(request: Request) -> date:
    return datetime.now(ZoneInfo(request.app.state.settings.timezone)).date()


Today = Annotated[date, Depends(get_today)]


def language(db: sqlite3.Connection) -> str:
    return get_setting(db, "language", "nl")


def find_recipe(db: sqlite3.Connection, recipe_id: int) -> dict[str, Any]:
    row = db.execute("SELECT * FROM recipes WHERE id = ?", [recipe_id]).fetchone()
    if row is None:
        raise HTTPException(404, "not_found")
    return as_dict(row)


def read_file(file: UploadFile) -> bytes:
    data = file.file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise HTTPException(413, "file_too_large")
    return data


# --- Login ------------------------------------------------------------------

public = APIRouter(prefix="/api/auth")


class Password(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class NewPassword(BaseModel):
    password: str = Field(min_length=10, max_length=256)
    language: Literal["nl", "en"] = "nl"


def _log_in(request: Request, response: Response, db: sqlite3.Connection) -> None:
    days = request.app.state.settings.session_days
    response.set_cookie(
        auth.COOKIE, auth.open_session(db, days), max_age=days * 86400,
        path="/", secure=True, httponly=True, samesite="strict",
    )  # fmt: skip


@public.get("/status")
def auth_status(request: Request, db: Db) -> dict[str, Any]:
    return {
        "is_set_up": auth.is_set_up(db),
        "logged_in": auth.is_logged_in(db, request.cookies.get(auth.COOKIE)),
        "language": language(db),
    }


@public.post("/setup")
def setup(body: NewPassword, request: Request, response: Response, db: Db) -> dict[str, bool]:
    db.execute("BEGIN IMMEDIATE")  # only one of two simultaneous setups can win
    if auth.is_set_up(db):
        raise HTTPException(409, "already_set_up")
    auth.set_password(db, body.password)
    set_setting(db, "language", body.language)
    _log_in(request, response, db)
    return {"ok": True}


@public.post("/login")
def login(body: Password, request: Request, response: Response, db: Db) -> dict[str, bool]:
    ip = request.client.host if request.client else "?"
    try:
        correct = auth.is_set_up(db) and auth.check_password(db, body.password, ip)
    except auth.TooMany:
        raise HTTPException(429, "too_many_attempts") from None
    if not correct:
        raise HTTPException(401, "wrong_password")
    _log_in(request, response, db)
    return {"ok": True}


@public.post("/logout")
def logout(request: Request, response: Response, db: Db) -> dict[str, bool]:
    auth.close_session(db, request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE, secure=True, httponly=True, samesite="strict")
    return {"ok": True}


# --- Recipes ----------------------------------------------------------------

api = APIRouter(prefix="/api", dependencies=[Depends(require_login)])


class IngredientIn(BaseModel):
    qty: float | None = Field(default=None, ge=0, le=100_000)
    unit: str = Field(default="", max_length=12)
    name: str = Field(min_length=1, max_length=120)
    note: str = Field(default="", max_length=200)


class RecipeIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    category: Category
    servings: int = Field(ge=1, le=50)
    minutes: int | None = Field(default=None, ge=0, le=6000)
    # A line of text is taken apart here, so the form can be one text field.
    ingredients: list[IngredientIn | Annotated[str, Field(min_length=1, max_length=300)]] = Field(
        max_length=80
    )
    steps: list[Annotated[str, Field(max_length=2000)]] = Field(max_length=60)
    notes: str = Field(default="", max_length=2000)


def recipe_out(db: sqlite3.Connection, recipe: dict[str, Any]) -> dict[str, Any]:
    return recipe | {"advice": storage.advise(recipe, get_setting(db, "fridge_rule", "nl"))}


@api.get("/recipes")
def list_recipes(db: Db) -> list[dict[str, Any]]:
    result = []
    for row in db.execute("SELECT * FROM recipes ORDER BY pinned DESC, id DESC"):
        recipe = recipe_out(db, as_dict(row))
        recipe["foods"] = [i["name"] for i in recipe.pop("ingredients")]
        del recipe["steps"], recipe["prep"], recipe["notes"]
        result.append(recipe)
    return result


@api.get("/recipes/{recipe_id}")
def get_recipe(recipe_id: RowId, db: Db) -> dict[str, Any]:
    return recipe_out(db, find_recipe(db, recipe_id))


def _columns(body: RecipeIn) -> dict[str, Any]:
    values = body.model_dump()
    values["ingredients"] = [
        tidy_ingredient(parse_line(i) if isinstance(i, str) else i) for i in values["ingredients"]
    ]
    values["steps"] = [s.strip() for s in values["steps"] if s.strip()]
    return values


@api.post("/recipes", status_code=201)
def add_recipe(body: RecipeIn, db: Db) -> dict[str, Any]:
    new_id = insert(db, "recipes", _columns(body) | {"prep": {}})
    return get_recipe(new_id, db)


@api.put("/recipes/{recipe_id}")
def change_recipe(recipe_id: RowId, body: RecipeIn, db: Db) -> dict[str, Any]:
    find_recipe(db, recipe_id)
    update(db, "recipes", recipe_id, _columns(body) | {"needs_check": 0})
    return get_recipe(recipe_id, db)


class RecipeFlags(BaseModel):
    pinned: bool | None = None
    needs_check: bool | None = None


@api.patch("/recipes/{recipe_id}")
def flag_recipe(recipe_id: RowId, body: RecipeFlags, db: Db) -> dict[str, Any]:
    find_recipe(db, recipe_id)
    if values := {k: int(v) for k, v in body.model_dump().items() if v is not None}:
        update(db, "recipes", recipe_id, values)
    return get_recipe(recipe_id, db)


@api.post("/recipes/{recipe_id}/image")
def set_image(recipe_id: RowId, file: UploadFile, db: Db, request: Request) -> dict[str, Any]:
    recipe = find_recipe(db, recipe_id)
    try:
        name = store(open_image(read_file(file)), request.app.state.settings.images_dir)
    except BadImage:
        raise HTTPException(415, "bad_image") from None
    update(db, "recipes", recipe_id, {"image": name})
    _remove_image(request, recipe["image"])
    return get_recipe(recipe_id, db)


@api.delete("/recipes/{recipe_id}")
def delete_recipe(recipe_id: RowId, db: Db, request: Request) -> dict[str, bool]:
    recipe = find_recipe(db, recipe_id)
    db.execute("DELETE FROM recipes WHERE id = ?", [recipe_id])
    db.commit()
    _remove_image(request, recipe["image"])
    return {"ok": True}


def _remove_image(request: Request, name: str | None) -> None:
    if name:
        (request.app.state.settings.images_dir / name).unlink(missing_ok=True)


@api.get("/images/{name}")
def image(name: Annotated[str, PathParam(pattern=r"^[0-9a-f]{32}\.webp$")], request: Request):
    path = request.app.state.settings.images_dir / name
    if not path.is_file():
        raise HTTPException(404, "not_found")
    return FileResponse(path, headers={"Cache-Control": "private, max-age=31536000, immutable"})


# --- Import -----------------------------------------------------------------


class ImportIn(BaseModel):
    link: str = Field(default="", max_length=2000)
    text: str = Field(default="", max_length=20_000)


def _start_import(request: Request, db: sqlite3.Connection, source: str, work) -> dict[str, Any]:
    db.execute(
        "DELETE FROM imports WHERE created_at < datetime('now', ?)", [f"-{IMPORT_MINUTES_KEPT} minutes"]
    )
    import_id = insert(db, "imports", {"source": source[:200], "status": "working", "step": "waiting"})
    db.commit()
    lang = language(db)
    db_path: Path = request.app.state.db_path

    def job() -> None:
        own = connect(db_path)

        def step(name: str) -> None:
            update(own, "imports", import_id, {"step": name})
            own.commit()

        try:
            recipe_id = insert(own, "recipes", work(lang, step))
            update(own, "imports", import_id, {"status": "done", "recipe_id": recipe_id})
        except ImportFailed as error:
            own.rollback()
            update(own, "imports", import_id, {"status": "failed", "error": str(error)})
        except Exception:
            log.exception("import failed")
            own.rollback()
            update(own, "imports", import_id, {"status": "failed", "error": "unknown"})
        finally:
            own.commit()
            own.close()

    request.app.state.jobs.submit(job)
    return get_import(import_id, db)


@api.post("/imports", status_code=202)
def import_link(body: ImportIn, db: Db, request: Request) -> dict[str, Any]:
    importer: Importer = request.app.state.importer
    link, text = body.link.strip(), body.text.strip()
    if link:
        if "://" not in link:
            link = f"https://{link}"
        return _start_import(request, db, link, lambda lang, step: importer.from_link(link, lang, step))
    if text:
        return _start_import(
            request, db, text.splitlines()[0], lambda lang, step: importer.from_text(text, lang, step)
        )
    raise HTTPException(422, "empty")


@api.post("/imports/photos", status_code=202)
def import_photos(files: list[UploadFile], db: Db, request: Request) -> dict[str, Any]:
    if len(files) > MAX_PHOTOS:
        raise HTTPException(422, "too_many_photos")
    photos = [read_file(file) for file in files]
    importer: Importer = request.app.state.importer
    return _start_import(
        request, db, files[0].filename or "photo",
        lambda lang, step: importer.from_photos(photos, lang, step),
    )  # fmt: skip


@api.get("/imports/{import_id}")
def get_import(import_id: RowId, db: Db) -> dict[str, Any]:
    row = db.execute("SELECT * FROM imports WHERE id = ?", [import_id]).fetchone()
    if row is None:
        raise HTTPException(404, "not_found")
    return dict(row)


# --- Planning ---------------------------------------------------------------


class MealIn(BaseModel):
    date: date
    servings: int = Field(ge=1, le=50)


class BatchChange(BaseModel):
    cook_date: date
    mode: Literal["fresh", "cooked", "raw"] = "fresh"
    meals: list[MealIn] = Field(min_length=1, max_length=14)


class BatchIn(BatchChange):
    recipe_id: int = Field(ge=1, le=2**62)


def _save_meals(db: sqlite3.Connection, batch_id: int, body: BatchChange) -> None:
    if any(meal.date < body.cook_date for meal in body.meals):
        raise HTTPException(422, "eaten_before_cooked")
    db.execute("DELETE FROM meals WHERE batch_id = ?", [batch_id])
    for meal in body.meals:
        insert(db, "meals", {"batch_id": batch_id, "date": meal.date.isoformat(), "servings": meal.servings})


def _batches(db: sqlite3.Connection, where: str, values: list) -> list[dict[str, Any]]:
    rule = get_setting(db, "fridge_rule", "nl")
    result = []
    for row in db.execute(
        f"""SELECT b.id, b.cook_date, b.mode, b.done_at, r.id AS recipe_id, r.title, r.category,
                   r.image, r.minutes, r.ingredients, r.prep
            FROM batches b JOIN recipes r ON r.id = b.recipe_id WHERE {where}
            ORDER BY b.cook_date, b.id""",
        values,
    ).fetchall():
        batch = as_dict(row)
        advice = storage.advise(batch, rule)
        del batch["ingredients"], batch["prep"]
        days = {"cooked": advice["cooked_days"], "raw": advice["raw_days"], "fresh": 0}[batch["mode"]]
        freezes = advice["raw_freezer"] if batch["mode"] == "raw" else advice["freezer"] != "poor"
        meals = []
        for meal in db.execute(
            "SELECT id, date, servings FROM meals WHERE batch_id = ? ORDER BY date, id", [batch["id"]]
        ):
            wait = (date.fromisoformat(meal["date"]) - date.fromisoformat(batch["cook_date"])).days
            keep = "fridge" if wait <= days else "freezer" if freezes else "too_long"
            meals.append(dict(meal) | {"keep": keep})
        result.append(batch | {"meals": meals, "keeps_days": days})
    return result


@api.get("/plan")
def get_plan(start: date, end: date, db: Db) -> list[dict[str, Any]]:
    span = [start.isoformat(), end.isoformat()]
    return _batches(
        db,
        "b.cook_date BETWEEN ? AND ? OR b.id IN (SELECT batch_id FROM meals WHERE date BETWEEN ? AND ?)",
        span * 2,
    )


@api.post("/plan", status_code=201)
def add_batch(body: BatchIn, db: Db) -> dict[str, Any]:
    find_recipe(db, body.recipe_id)
    batch_id = insert(
        db,
        "batches",
        {"recipe_id": body.recipe_id, "cook_date": body.cook_date.isoformat(), "mode": body.mode},
    )
    _save_meals(db, batch_id, body)
    return _batches(db, "b.id = ?", [batch_id])[0]


@api.put("/plan/{batch_id}")
def change_batch(batch_id: RowId, body: BatchChange, db: Db) -> dict[str, Any]:
    row = db.execute("SELECT done_at FROM batches WHERE id = ?", [batch_id]).fetchone()
    if row is None:
        raise HTTPException(404, "not_found")
    if row["done_at"]:  # the inventory was already updated for it
        raise HTTPException(409, "already_done")
    update(db, "batches", batch_id, {"cook_date": body.cook_date.isoformat(), "mode": body.mode})
    _save_meals(db, batch_id, body)
    return _batches(db, "b.id = ?", [batch_id])[0]


@api.delete("/plan/{batch_id}")
def delete_batch(batch_id: RowId, db: Db) -> dict[str, bool]:
    if not db.execute("DELETE FROM batches WHERE id = ?", [batch_id]).rowcount:
        raise HTTPException(404, "not_found")
    return {"ok": True}


# --- Done cooking -----------------------------------------------------------


class Left(BaseModel):
    id: int = Field(ge=1, le=2**62)
    qty: float = Field(ge=0, le=1_000_000)


class DoneIn(BaseModel):
    servings: int = Field(ge=1, le=700)
    batch_id: int | None = Field(default=None, ge=1, le=2**62)
    left: list[Left] = Field(default=[], max_length=200)


@api.get("/recipes/{recipe_id}/leftovers")
def get_leftovers(recipe_id: RowId, servings: int, db: Db) -> list[dict[str, Any]]:
    if not 1 <= servings <= 700:
        raise HTTPException(422, "servings")
    return leftovers(db, find_recipe(db, recipe_id), servings)


@api.post("/recipes/{recipe_id}/done")
def finish_recipe(recipe_id: RowId, body: DoneIn, db: Db, today: Today) -> dict[str, bool]:
    find_recipe(db, recipe_id)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    if body.batch_id:
        changed = db.execute(
            "UPDATE batches SET done_at = ? WHERE id = ? AND recipe_id = ? AND done_at IS NULL",
            [now, body.batch_id, recipe_id],
        ).rowcount
        if not changed:
            raise HTTPException(409, "already_done")
    else:
        day = today.isoformat()
        batch_id = insert(
            db, "batches", {"recipe_id": recipe_id, "cook_date": day, "mode": "fresh", "done_at": now}
        )
        insert(db, "meals", {"batch_id": batch_id, "date": day, "servings": body.servings})
    for left in body.left:
        _set_stock(db, left.id, left.qty)
    return {"ok": True}


def _set_stock(db: sqlite3.Connection, row_id: int, qty: float) -> None:
    if qty <= 0:
        db.execute("DELETE FROM inventory WHERE id = ?", [row_id])
    else:
        db.execute(
            "UPDATE inventory SET qty = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            [round(qty, 2), row_id],
        )


# --- Shopping list ----------------------------------------------------------


@api.get("/shopping")
def get_shopping(week: date, db: Db, today: Today) -> dict[str, Any]:
    return shopping_list(db, week_start(week), today)


class ExtraIn(BaseModel):
    week: date
    name: str = Field(min_length=1, max_length=120)
    qty: float = Field(default=1, gt=0, le=1_000_000)
    unit: Literal["g", "ml", "pcs"] = "pcs"


@api.post("/shopping/extra", status_code=201)
def add_extra(body: ExtraIn, db: Db) -> dict[str, bool]:
    food = find_food(body.name)
    row = {"week": week_start(body.week).isoformat(), "name": body.name.strip()}
    insert(
        db, "shopping_extra", row | {"food": food.key, "grp": food.group, "qty": body.qty, "unit": body.unit}
    )
    return {"ok": True}


@api.delete("/shopping/extra/{extra_id}")
def delete_extra(extra_id: RowId, db: Db) -> dict[str, bool]:
    db.execute("DELETE FROM shopping_extra WHERE id = ?", [extra_id])
    db.execute("DELETE FROM shopping_ticks WHERE key = ?", [f"extra-{extra_id}"])
    return {"ok": True}


class TickIn(BaseModel):
    week: date
    key: str = Field(max_length=200)
    ticked: bool


@api.post("/shopping/tick")
def tick(body: TickIn, db: Db) -> dict[str, bool]:
    values = [week_start(body.week).isoformat(), body.key]
    if body.ticked:
        db.execute("INSERT OR IGNORE INTO shopping_ticks VALUES (?, ?)", values)
    else:
        db.execute("DELETE FROM shopping_ticks WHERE week = ? AND key = ?", values)
    return {"ok": True}


class WeekIn(BaseModel):
    week: date


@api.post("/shopping/bought")
def bought(body: WeekIn, db: Db, today: Today) -> dict[str, int]:
    """Moves everything that is ticked off to the inventory."""
    week = week_start(body.week)
    count = 0
    for line in shopping_list(db, week, today)["items"]:
        if not line["ticked"]:
            continue
        food = find_food(line["name"]) if line["extra_id"] else food_of({"food": line["key"]})
        add_to_stock(db, line["name"], food, line["qty"], line["unit"])
        if line["extra_id"]:
            db.execute("DELETE FROM shopping_extra WHERE id = ?", [line["extra_id"]])
        count += 1
    db.execute("DELETE FROM shopping_ticks WHERE week = ?", [week.isoformat()])
    return {"count": count}


# --- Inventory and receipts -------------------------------------------------


class StockIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    qty: float = Field(gt=0, le=1_000_000)
    unit: Literal["g", "ml", "pcs"]
    food: str = Field(default="", max_length=120)


class StockList(BaseModel):
    items: list[StockIn] = Field(min_length=1, max_length=200)
    # Which receipt from the other app these came from, so it is not offered again.
    receipt: str | None = Field(default=None, max_length=60)


class StockChange(BaseModel):
    qty: float | None = Field(default=None, ge=0, le=1_000_000)
    name: str | None = Field(default=None, min_length=1, max_length=120)
    unit: Literal["g", "ml", "pcs"] | None = None


@api.get("/inventory")
def list_inventory(db: Db) -> list[dict[str, Any]]:
    rows = db.execute("SELECT * FROM inventory ORDER BY name COLLATE NOCASE")
    return [dict(row) | {"aisle": AISLE_OF.get(row["grp"], "other")} for row in rows]


@api.post("/inventory", status_code=201)
def add_inventory(body: StockList, db: Db) -> dict[str, int]:
    if body.receipt:
        new = db.execute("INSERT OR IGNORE INTO receipts_handled VALUES ('maanbegroting', ?)", [body.receipt])
        if not new.rowcount:
            raise HTTPException(409, "already_done")
    for item in body.items:
        add_to_stock(db, item.name.strip(), find_food(item.name, item.food), item.qty, item.unit)
    return {"count": len(body.items)}


@api.patch("/inventory/{row_id}")
def change_inventory(row_id: RowId, body: StockChange, db: Db) -> dict[str, bool]:
    if db.execute("SELECT 1 FROM inventory WHERE id = ?", [row_id]).fetchone() is None:
        raise HTTPException(404, "not_found")
    if body.name:
        food = find_food(body.name)
        update(db, "inventory", row_id, {"name": body.name.strip(), "food": food.key, "grp": food.group})
    if body.unit:
        update(db, "inventory", row_id, {"unit": body.unit})
    if body.qty is not None:
        _set_stock(db, row_id, body.qty)
    return {"ok": True}


@api.delete("/inventory/{row_id}")
def delete_inventory(row_id: RowId, db: Db) -> dict[str, bool]:
    db.execute("DELETE FROM inventory WHERE id = ?", [row_id])
    return {"ok": True}


@api.post("/receipts/scan")
def scan_receipt(file: UploadFile, db: Db, request: Request) -> dict[str, Any]:
    data = read_file(file)
    settings: Settings = request.app.state.settings
    is_pdf = data.startswith(b"%PDF")
    try:
        result = scan(data, is_pdf, request.app.state.reader, language(db), settings.ocr_languages)
    except BadImage:
        raise HTTPException(415, "bad_image") from None
    except Exception as error:  # pypdf and Tesseract raise their own
        log.warning("receipt could not be read: %r", error)
        raise HTTPException(422, "unreadable") from None
    if not result["items"]:
        raise HTTPException(422, "nothing_found")
    return result


def _linked_item(item: dict[str, Any]) -> dict[str, Any]:
    """Maanbegroting keeps weights in kg in the same field as the number of packages."""
    quantity = float(item["quantity"])
    if quantity.is_integer():
        return {"name": item["name"], "count": quantity}
    return {"name": item["name"], "count": 1, "size": f"{quantity} kg"}


@api.get("/receipts/linked")
def linked_receipts(db: Db, request: Request) -> dict[str, Any]:
    """Receipts that were confirmed in Maanbegroting and not handled here yet."""
    settings: Settings = request.app.state.settings
    if not settings.maanbegroting_url or not settings.maanbegroting_token:
        return {"status": "off", "receipts": []}
    try:
        with httpx.Client(timeout=10, transport=request.app.state.link_transport) as client:
            answer = client.get(
                f"{settings.maanbegroting_url.rstrip('/')}/api/kitchen/receipts",
                headers={"authorization": f"Bearer {settings.maanbegroting_token.get_secret_value()}"},
            )
    except (httpx.HTTPError, httpx.InvalidURL):
        return {"status": "unreachable", "receipts": []}
    if answer.status_code != 200:
        # An older version answers 401 to any address it does not know.
        wrong = answer.status_code == 401 and "wrong_token" in answer.text
        status = "wrong_token" if wrong else "outdated"
        return {"status": status, "receipts": []}
    handled = {r[0] for r in db.execute("SELECT ref FROM receipts_handled WHERE source = 'maanbegroting'")}
    try:
        receipts = [
            {
                "ref": str(r["id"]),
                "date": str(r["date"]),
                "shop": str(r["shop"]),
                "items": propose([_linked_item(i) for i in r["items"]]),
            }
            for r in answer.json()["receipts"]
            if str(r["id"]) not in handled
        ]
    except (ValueError, KeyError, TypeError):
        return {"status": "outdated", "receipts": []}
    return {"status": "on", "receipts": receipts}


@api.post("/receipts/linked/{ref}/skip")
def skip_receipt(ref: Annotated[str, PathParam(max_length=60)], db: Db) -> dict[str, bool]:
    db.execute("INSERT OR IGNORE INTO receipts_handled VALUES ('maanbegroting', ?)", [ref])
    return {"ok": True}


# --- Settings ---------------------------------------------------------------


class SettingsIn(BaseModel):
    language: Literal["nl", "en"] | None = None
    fridge_rule: Literal["nl", "us"] | None = None
    household: int | None = Field(default=None, ge=1, le=20)


@api.get("/settings")
def get_settings(db: Db, request: Request) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    return {
        "language": language(db),
        "fridge_rule": get_setting(db, "fridge_rule", "nl"),
        "household": int(get_setting(db, "household", "2")),
        "reader": request.app.state.reader.name,
        "maanbegroting": bool(settings.maanbegroting_url and settings.maanbegroting_token),
    }


@api.patch("/settings")
def change_settings(body: SettingsIn, db: Db, request: Request) -> dict[str, Any]:
    for key, value in body.model_dump(exclude_none=True).items():
        set_setting(db, key, str(value))
    return get_settings(db, request)


@api.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
def unknown(path: str) -> None:
    raise HTTPException(404, "not_found")


# --- Building the app -------------------------------------------------------


def _is_cross_site(request: Request, settings: Settings) -> bool:
    site = request.headers.get("sec-fetch-site")
    if site and site not in ("same-origin", "none"):
        return True
    origin = request.headers.get("origin")
    allowed = {request.headers.get("host", ""), urlsplit(settings.public_base_url).netloc}
    return bool(origin) and urlsplit(origin).netloc not in allowed


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        settings.images_dir.mkdir(parents=True, exist_ok=True)
        migrate(app.state.db_path)
        app.state.jobs = ThreadPoolExecutor(max_workers=2, thread_name_prefix="import")
        yield
        app.state.jobs.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="Maankeuken", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.db_path = settings.data_dir / "maankeuken.db"
    app.state.reader = Reader(settings)
    app.state.importer = Importer(settings, app.state.reader)
    app.state.link_transport = None

    @app.middleware("http")
    async def protect(request: Request, call_next):
        length = request.headers.get("content-length", "0")
        if request.method not in ("GET", "HEAD") and _is_cross_site(request, settings):
            response = JSONResponse({"detail": "cross_site_request"}, status_code=403)
        elif "chunked" in request.headers.get("transfer-encoding", "").lower():
            response = JSONResponse({"detail": "length_required"}, status_code=411)
        elif not length.isdigit() or int(length) > MAX_BODY:
            response = JSONResponse({"detail": "file_too_large"}, status_code=413)
        else:
            response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
            "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(public)
    app.include_router(api)

    @app.get("/{path:path}", include_in_schema=False)
    def website(path: str) -> FileResponse:
        root = settings.frontend_dir.resolve()
        file = (root / path).resolve()
        if path and file.is_relative_to(root) and file.is_file():
            # Files in assets have a hash in their name; the rest must be checked for updates.
            fixed = path.startswith("assets/")
            cache = "public, max-age=31536000, immutable" if fixed else "no-cache"
            return FileResponse(file, headers={"Cache-Control": cache})
        if not (root / "index.html").is_file():
            raise HTTPException(404, "not_found")
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})

    return app


