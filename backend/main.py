"""The app: accounts, recipes, planning, shopping list and inventory."""

import logging
import shutil
import sqlite3
import uuid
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

from backend import accounts, auth, storage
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


def get_me(request: Request, db: Db) -> dict[str, Any]:
    user = auth.session_user(db, request.cookies.get(auth.COOKIE))
    if user is None:
        raise HTTPException(401, "unauthorized")
    return user


Me = Annotated[dict[str, Any], Depends(get_me)]


def get_manager(me: Me) -> dict[str, Any]:
    if not me["manager"]:
        raise HTTPException(403, "managers_only")
    return me


Manager = Annotated[dict[str, Any], Depends(get_manager)]


def get_today(request: Request) -> date:
    return datetime.now(ZoneInfo(request.app.state.settings.timezone)).date()


Today = Annotated[date, Depends(get_today)]


def find_recipe(db: sqlite3.Connection, recipe_id: int) -> dict[str, Any]:
    row = db.execute("SELECT * FROM recipes WHERE id = ?", [recipe_id]).fetchone()
    if row is None:
        raise HTTPException(404, "not_found")
    return as_dict(row)


def in_kitchen(db: sqlite3.Connection, table: str, row_id: int, me: dict[str, Any]) -> sqlite3.Row:
    """A row of the planning, inventory or shopping list, if it is in the user's own kitchen."""
    row = db.execute(
        f"SELECT * FROM {table} WHERE id = ? AND kitchen_id = ?", [row_id, me["kitchen_id"]]
    ).fetchone()
    if row is None:
        raise HTTPException(404, "not_found")
    return row


def read_file(file: UploadFile) -> bytes:
    data = file.file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise HTTPException(413, "file_too_large")
    return data


# --- Login ------------------------------------------------------------------

public = APIRouter(prefix="/api/auth")


Name = Annotated[str, Field(min_length=1, max_length=40, pattern=r"\S")]
NewPassword = Annotated[str, Field(min_length=10, max_length=256)]


class Login(BaseModel):
    name: Name
    password: str = Field(min_length=1, max_length=256)


class NewAccount(BaseModel):
    name: Name
    password: NewPassword
    language: Literal["nl", "en"] = "nl"


def _log_in(request: Request, response: Response, db: sqlite3.Connection, user_id: int) -> None:
    days = request.app.state.settings.session_days
    response.set_cookie(
        auth.COOKIE, auth.open_session(db, user_id, days), max_age=days * 86400,
        path="/", secure=True, httponly=True, samesite="strict",
    )  # fmt: skip


def _visitor(request: Request) -> str:
    return request.client.host if request.client else "?"


@public.get("/status")
def auth_status(request: Request, db: Db) -> dict[str, Any]:
    user = auth.session_user(db, request.cookies.get(auth.COOKIE))
    return {
        "is_set_up": auth.is_set_up(db),
        "language": user["language"] if user else get_setting(db, "language", "nl"),
        "user": {k: user[k] for k in ("id", "name", "manager")} if user else None,
    }


@public.post("/setup")
def setup(body: NewAccount, request: Request, response: Response, db: Db) -> dict[str, bool]:
    """The first account manages the others."""
    db.execute("BEGIN IMMEDIATE")  # only one of two simultaneous setups can win
    if auth.is_set_up(db):
        raise HTTPException(409, "already_set_up")
    user_id = auth.add_user(db, body.name.strip(), body.password, body.language, manager=True)
    set_setting(db, "language", body.language)
    _log_in(request, response, db, user_id)
    return {"ok": True}


@public.post("/register", status_code=202)
def register(body: NewAccount, request: Request, db: Db) -> dict[str, bool]:
    """Asks for an account. Nothing can be done with it until the manager agrees."""
    if not auth.is_set_up(db):
        raise HTTPException(409, "not_set_up")
    try:
        auth.count_attempt(db, f"new {_visitor(request)}", auth.MAX_REQUESTS)
    except auth.TooMany:
        raise HTTPException(429, "too_many_attempts") from None
    if db.execute("SELECT count(*) FROM users WHERE active = 0").fetchone()[0] >= auth.MAX_WAITING:
        raise HTTPException(429, "too_many_waiting")
    try:
        auth.add_user(db, body.name.strip(), body.password, body.language)
    except auth.NameTaken:
        raise HTTPException(409, "name_taken") from None
    return {"ok": True}


@public.post("/login")
def login(body: Login, request: Request, response: Response, db: Db) -> dict[str, bool]:
    try:
        user = auth.check_password(db, body.name.strip(), body.password, _visitor(request))
    except auth.TooMany:
        raise HTTPException(429, "too_many_attempts") from None
    if user is None:
        raise HTTPException(401, "wrong_password")
    if not user["active"]:
        raise HTTPException(403, "waiting_for_approval")
    _log_in(request, response, db, user["id"])
    return {"ok": True}


@public.post("/logout")
def logout(request: Request, response: Response, db: Db) -> dict[str, bool]:
    auth.close_session(db, request.cookies.get(auth.COOKIE))
    response.delete_cookie(auth.COOKIE, secure=True, httponly=True, samesite="strict")
    return {"ok": True}


# --- Recipes ----------------------------------------------------------------

api = APIRouter(prefix="/api", dependencies=[Depends(get_me)])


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


def recipe_out(db: sqlite3.Connection, recipe: dict[str, Any], me: dict[str, Any]) -> dict[str, Any]:
    mine = db.execute(
        "SELECT pinned FROM book WHERE user_id = ? AND recipe_id = ?", [me["id"], recipe["id"]]
    ).fetchone()
    adder = db.execute("SELECT name FROM users WHERE id = ?", [recipe["added_by"]]).fetchone()
    return recipe | {
        "advice": storage.advise(recipe, me["fridge_rule"]),
        "in_book": mine is not None,
        "pinned": mine["pinned"] if mine else 0,
        "can_edit": _is_theirs(recipe, me),
        "added_by": adder["name"] if adder else None,
    }


def _is_theirs(recipe: dict[str, Any], me: dict[str, Any]) -> bool:
    return bool(me["manager"]) or recipe["added_by"] == me["id"]


def _put_in_book(db: sqlite3.Connection, user_id: int, recipe_id: int, pinned: int = 0) -> None:
    db.execute("INSERT OR IGNORE INTO book VALUES (?, ?, ?)", [user_id, recipe_id, pinned])


@api.get("/recipes")
def list_recipes(db: Db, me: Me) -> list[dict[str, Any]]:
    """The user's own recipe book."""
    result = []
    for row in db.execute(
        """SELECT r.* FROM recipes r JOIN book b ON b.recipe_id = r.id WHERE b.user_id = ?
           ORDER BY b.pinned DESC, r.id DESC""",
        [me["id"]],
    ).fetchall():
        recipe = recipe_out(db, as_dict(row), me)
        recipe["foods"] = [i["name"] for i in recipe.pop("ingredients")]
        del recipe["steps"], recipe["prep"], recipe["notes"]
        result.append(recipe)
    return result


@api.get("/recipes/everyone")
def everyones_recipes(db: Db, me: Me) -> list[dict[str, Any]]:
    """Short lines for the browser. Someone's own version of a recipe is not in it, but does count
    as having that recipe."""
    rows = db.execute(
        """SELECT r.id, r.title, r.category, r.minutes, r.ingredients, u.name AS added_by,
                  EXISTS (SELECT 1 FROM book b JOIN recipes o ON o.id = b.recipe_id
                          WHERE b.user_id = ? AND (o.id = r.id OR o.copy_of = r.id)) AS in_book
           FROM recipes r LEFT JOIN users u ON u.id = r.added_by
           WHERE r.copy_of IS NULL ORDER BY r.title COLLATE NOCASE""",
        [me["id"]],
    )
    result = []
    for row in rows:
        recipe = as_dict(row)
        recipe["foods"] = [i["name"] for i in recipe.pop("ingredients")]
        result.append(recipe)
    return result


@api.get("/recipes/{recipe_id}")
def get_recipe(recipe_id: RowId, db: Db, me: Me) -> dict[str, Any]:
    return recipe_out(db, find_recipe(db, recipe_id), me)


@api.put("/book/{recipe_id}")
def add_to_book(recipe_id: RowId, db: Db, me: Me) -> dict[str, bool]:
    find_recipe(db, recipe_id)
    _put_in_book(db, me["id"], recipe_id)
    return {"ok": True}


@api.delete("/book/{recipe_id}")
def take_from_book(recipe_id: RowId, db: Db, me: Me) -> dict[str, bool]:
    db.execute("DELETE FROM book WHERE user_id = ? AND recipe_id = ?", [me["id"], recipe_id])
    return {"ok": True}


def _columns(body: RecipeIn) -> dict[str, Any]:
    values = body.model_dump()
    values["ingredients"] = [
        tidy_ingredient(parse_line(i) if isinstance(i, str) else i) for i in values["ingredients"]
    ]
    values["steps"] = [s.strip() for s in values["steps"] if s.strip()]
    return values


@api.post("/recipes", status_code=201)
def add_recipe(body: RecipeIn, db: Db, me: Me) -> dict[str, Any]:
    new_id = insert(db, "recipes", _columns(body) | {"prep": {}, "added_by": me["id"]})
    _put_in_book(db, me["id"], new_id)
    return get_recipe(new_id, db, me)


@api.put("/recipes/{recipe_id}")
def change_recipe(recipe_id: RowId, body: RecipeIn, db: Db, me: Me, request: Request) -> dict[str, Any]:
    """Changes a recipe for everyone, or makes an own version when someone else added it."""
    recipe = find_recipe(db, recipe_id)
    values = _columns(body) | {"needs_check": 0}
    if _is_theirs(recipe, me):
        update(db, "recipes", recipe_id, values)
        return get_recipe(recipe_id, db, me)
    folder = request.app.state.settings.images_dir
    image = None
    if recipe["image"] and (folder / recipe["image"]).is_file():
        image = f"{uuid.uuid4().hex}.webp"
        shutil.copyfile(folder / recipe["image"], folder / image)
    kept = {k: recipe[k] for k in ("prep", "source_url")}
    copy = {"added_by": me["id"], "copy_of": recipe["copy_of"] or recipe_id, "image": image}
    new_id = insert(db, "recipes", values | kept | copy)
    pinned = recipe_out(db, recipe, me)["pinned"]
    take_from_book(recipe_id, db, me)
    _put_in_book(db, me["id"], new_id, pinned)
    return get_recipe(new_id, db, me)


def _own_recipe(db: sqlite3.Connection, recipe_id: int, me: dict[str, Any]) -> dict[str, Any]:
    recipe = find_recipe(db, recipe_id)
    if not _is_theirs(recipe, me):
        raise HTTPException(403, "not_yours")
    return recipe


class RecipeFlags(BaseModel):
    pinned: bool | None = None
    needs_check: bool | None = None


@api.patch("/recipes/{recipe_id}")
def flag_recipe(recipe_id: RowId, body: RecipeFlags, db: Db, me: Me) -> dict[str, Any]:
    if body.needs_check is not None:
        _own_recipe(db, recipe_id, me)
        update(db, "recipes", recipe_id, {"needs_check": int(body.needs_check)})
    if body.pinned is not None:
        add_to_book(recipe_id, db, me)
        db.execute(
            "UPDATE book SET pinned = ? WHERE user_id = ? AND recipe_id = ?",
            [int(body.pinned), me["id"], recipe_id],
        )
    return get_recipe(recipe_id, db, me)


@api.post("/recipes/{recipe_id}/image")
def set_image(recipe_id: RowId, file: UploadFile, db: Db, me: Me, request: Request) -> dict[str, Any]:
    recipe = _own_recipe(db, recipe_id, me)
    try:
        name = store(open_image(read_file(file)), request.app.state.settings.images_dir)
    except BadImage:
        raise HTTPException(415, "bad_image") from None
    update(db, "recipes", recipe_id, {"image": name})
    _remove_image(request, recipe["image"])
    return get_recipe(recipe_id, db, me)


@api.delete("/recipes/{recipe_id}")
def delete_recipe(recipe_id: RowId, db: Db, me: Me, request: Request) -> dict[str, bool]:
    """For everyone. DELETE /book/{id} only takes it out of the own book."""
    recipe = _own_recipe(db, recipe_id, me)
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


def _start_import(
    request: Request, db: sqlite3.Connection, me: dict[str, Any], source: str, work
) -> dict[str, Any]:
    db.execute(
        "DELETE FROM imports WHERE created_at < datetime('now', ?)", [f"-{IMPORT_MINUTES_KEPT} minutes"]
    )
    token = _spend_token(request, db, me)
    if token is None and request.app.state.reader.available:
        raise HTTPException(403, "no_tokens")
    import_id = insert(
        db,
        "imports",
        {"user_id": me["id"], "source": source[:200], "status": "working", "step": "waiting"},
    )
    db.commit()
    db_path: Path = request.app.state.db_path

    def job() -> None:
        own = connect(db_path)
        steps = []

        def step(name: str) -> None:
            steps.append(name)
            update(own, "imports", import_id, {"step": name})
            own.commit()

        def fail(code: str) -> None:
            own.rollback()
            update(own, "imports", import_id, {"status": "failed", "error": code})
            # Only what the AI really read costs a token.
            if "reading" not in steps or code.startswith("ai_"):
                accounts.give_back(own, token)

        try:
            recipe_id = insert(own, "recipes", work(me["language"], step) | {"added_by": me["id"]})
            _put_in_book(own, me["id"], recipe_id)
            update(own, "imports", import_id, {"status": "done", "recipe_id": recipe_id})
        except ImportFailed as error:
            fail(str(error))
        except Exception:
            log.exception("import failed")
            fail("unknown")
        finally:
            own.commit()
            own.close()

    request.app.state.jobs.submit(job)
    return get_import(import_id, db, me)


def _spend_token(request: Request, db: sqlite3.Connection, me: dict[str, Any]) -> int | None:
    """None when there are none left, or when there is no AI that would cost anything."""
    if not request.app.state.reader.available:
        return None
    return accounts.spend(db, me, request.app.state.settings.timezone)


@api.post("/imports", status_code=202)
def import_link(body: ImportIn, db: Db, me: Me, request: Request) -> dict[str, Any]:
    importer: Importer = request.app.state.importer
    link, text = body.link.strip(), body.text.strip()
    if link:
        if "://" not in link:
            link = f"https://{link}"
        if known := _already_added(db, link, me):
            return known
        return _start_import(
            request, db, me, link, lambda lang, step: importer.from_link(link, lang, step)
        )
    if text:
        return _start_import(
            request, db, me, text.splitlines()[0], lambda lang, step: importer.from_text(text, lang, step)
        )
    raise HTTPException(422, "empty")


def _already_added(db: sqlite3.Connection, link: str, me: dict[str, Any]) -> dict[str, Any] | None:
    """Someone else fetched this link before: that one goes into the book, and costs no token."""
    row = db.execute(
        """SELECT id FROM recipes r WHERE source_url = ? AND copy_of IS NULL AND NOT EXISTS (
               SELECT 1 FROM book b JOIN recipes o ON o.id = b.recipe_id
               WHERE b.user_id = ? AND (o.id = r.id OR o.copy_of = r.id)) ORDER BY id LIMIT 1""",
        [link, me["id"]],
    ).fetchone()
    if row is None:
        return None
    _put_in_book(db, me["id"], row["id"])
    done = {"user_id": me["id"], "source": link[:200], "status": "done", "step": "reading"}
    return get_import(insert(db, "imports", done | {"recipe_id": row["id"]}), db, me)


@api.post("/imports/photos", status_code=202)
def import_photos(files: list[UploadFile], db: Db, me: Me, request: Request) -> dict[str, Any]:
    if len(files) > MAX_PHOTOS:
        raise HTTPException(422, "too_many_photos")
    photos = [read_file(file) for file in files]
    importer: Importer = request.app.state.importer
    return _start_import(
        request, db, me, files[0].filename or "photo",
        lambda lang, step: importer.from_photos(photos, lang, step),
    )  # fmt: skip


@api.get("/imports/{import_id}")
def get_import(import_id: RowId, db: Db, me: Me) -> dict[str, Any]:
    row = db.execute(
        "SELECT * FROM imports WHERE id = ? AND user_id = ?", [import_id, me["id"]]
    ).fetchone()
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


def _batches(
    db: sqlite3.Connection, me: dict[str, Any], where: str, values: list
) -> list[dict[str, Any]]:
    result = []
    for row in db.execute(
        f"""SELECT b.id, b.cook_date, b.mode, b.done_at, r.id AS recipe_id, r.title, r.category,
                   r.image, r.minutes, r.ingredients, r.prep
            FROM batches b JOIN recipes r ON r.id = b.recipe_id 
            WHERE b.kitchen_id = ? AND ({where}) ORDER BY b.cook_date, b.id""",
        [me["kitchen_id"], *values],
    ).fetchall():
        batch = as_dict(row)
        advice = storage.advise(batch, me["fridge_rule"])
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
def get_plan(start: date, end: date, db: Db, me: Me) -> list[dict[str, Any]]:
    span = [start.isoformat(), end.isoformat()]
    return _batches(
        db,
        me,
        "b.cook_date BETWEEN ? AND ? OR b.id IN (SELECT batch_id FROM meals WHERE date BETWEEN ? AND ?)",
        span * 2,
    )


@api.post("/plan", status_code=201)
def add_batch(body: BatchIn, db: Db, me: Me) -> dict[str, Any]:
    find_recipe(db, body.recipe_id)
    batch_id = insert(
        db,
        "batches",
        {
            "kitchen_id": me["kitchen_id"], "recipe_id": body.recipe_id,
            "cook_date": body.cook_date.isoformat(), "mode": body.mode,
        },  # fmt: skip
    )
    _save_meals(db, batch_id, body)
    return _batches(db, me, "b.id = ?", [batch_id])[0]


@api.put("/plan/{batch_id}")
def change_batch(batch_id: RowId, body: BatchChange, db: Db, me: Me) -> dict[str, Any]:
    if in_kitchen(db, "batches", batch_id, me)["done_at"]:  # the inventory was already updated for it
        raise HTTPException(409, "already_done")
    update(db, "batches", batch_id, {"cook_date": body.cook_date.isoformat(), "mode": body.mode})
    _save_meals(db, batch_id, body)
    return _batches(db, me, "b.id = ?", [batch_id])[0]


@api.delete("/plan/{batch_id}")
def delete_batch(batch_id: RowId, db: Db, me: Me) -> dict[str, bool]:
    in_kitchen(db, "batches", batch_id, me)
    db.execute("DELETE FROM batches WHERE id = ?", [batch_id])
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
def get_leftovers(recipe_id: RowId, servings: int, db: Db, me: Me) -> list[dict[str, Any]]:
    if not 1 <= servings <= 700:
        raise HTTPException(422, "servings")
    return leftovers(db, me["kitchen_id"], find_recipe(db, recipe_id), servings)


@api.post("/recipes/{recipe_id}/done")
def finish_recipe(
    recipe_id: RowId, body: DoneIn, db: Db, me: Me, today: Today
) -> dict[str, bool]:
    find_recipe(db, recipe_id)
    now = datetime.now(UTC).isoformat(timespec="seconds")
    if body.batch_id:
        changed = db.execute(
            """UPDATE batches SET done_at = ? WHERE id = ? AND recipe_id = ? AND kitchen_id = ?
               AND done_at IS NULL""",
            [now, body.batch_id, recipe_id, me["kitchen_id"]],
        ).rowcount
        if not changed:
            raise HTTPException(409, "already_done")
    else:
        day = today.isoformat()
        batch_id = insert(
            db,
            "batches",
            {
                "kitchen_id": me["kitchen_id"], "recipe_id": recipe_id,
                "cook_date": day, "mode": "fresh", "done_at": now,
            },  # fmt: skip
        )
        insert(db, "meals", {"batch_id": batch_id, "date": day, "servings": body.servings})
    for left in body.left:
        _set_stock(db, me, left.id, left.qty)
    return {"ok": True}


def _set_stock(db: sqlite3.Connection, me: dict[str, Any], row_id: int, qty: float) -> None:
    here = [row_id, me["kitchen_id"]]
    if qty <= 0:
        db.execute("DELETE FROM inventory WHERE id = ? AND kitchen_id = ?", here)
    else:
        db.execute(
            "UPDATE inventory SET qty = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ? AND kitchen_id = ?",
            [round(qty, 2), *here],
        )


# --- Shopping list ----------------------------------------------------------


@api.get("/shopping")
def get_shopping(week: date, db: Db, me: Me, today: Today) -> dict[str, Any]:
    return shopping_list(db, me["kitchen_id"], week_start(week), today)


class ExtraIn(BaseModel):
    week: date
    name: str = Field(min_length=1, max_length=120)
    qty: float = Field(default=1, gt=0, le=1_000_000)
    unit: Literal["g", "ml", "pcs"] = "pcs"


@api.post("/shopping/extra", status_code=201)
def add_extra(body: ExtraIn, db: Db, me: Me) -> dict[str, bool]:
    food = find_food(body.name)
    row = {
        "kitchen_id": me["kitchen_id"], "week": week_start(body.week).isoformat(),
        "name": body.name.strip(), "food": food.key, "grp": food.group,
        "qty": body.qty, "unit": body.unit,
    }  # fmt: skip
    insert(db, "shopping_extra", row)
    return {"ok": True}


@api.delete("/shopping/extra/{extra_id}")
def delete_extra(extra_id: RowId, db: Db, me: Me) -> dict[str, bool]:
    in_kitchen(db, "shopping_extra", extra_id, me)
    db.execute("DELETE FROM shopping_extra WHERE id = ?", [extra_id])
    db.execute("DELETE FROM shopping_ticks WHERE key = ?", [f"extra-{extra_id}"])
    return {"ok": True}


class TickIn(BaseModel):
    week: date
    key: str = Field(max_length=200)
    ticked: bool


@api.post("/shopping/tick")
def tick(body: TickIn, db: Db, me: Me) -> dict[str, bool]:
    values = [me["kitchen_id"], week_start(body.week).isoformat(), body.key]
    if body.ticked:
        db.execute("INSERT OR IGNORE INTO shopping_ticks VALUES (?, ?, ?)", values)
    else:
        db.execute(
            "DELETE FROM shopping_ticks WHERE kitchen_id = ? AND week = ? AND key = ?", values
        )
    return {"ok": True}


class WeekIn(BaseModel):
    week: date


@api.post("/shopping/bought")
def bought(body: WeekIn, db: Db, me: Me, today: Today) -> dict[str, int]:
    """Moves everything that is ticked off to the inventory."""
    week, kitchen = week_start(body.week), me["kitchen_id"]
    count = 0
    for line in shopping_list(db, kitchen, week, today)["items"]:
        if not line["ticked"]:
            continue
        food = find_food(line["name"]) if line["extra_id"] else food_of({"food": line["key"]})
        add_to_stock(db, kitchen, line["name"], food, line["qty"], line["unit"])
        if line["extra_id"]:
            db.execute("DELETE FROM shopping_extra WHERE id = ?", [line["extra_id"]])
        count += 1
    db.execute(
        "DELETE FROM shopping_ticks WHERE kitchen_id = ? AND week = ?", [kitchen, week.isoformat()]
    )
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
def list_inventory(db: Db, me: Me) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT * FROM inventory WHERE kitchen_id = ? ORDER BY name COLLATE NOCASE", [me["kitchen_id"]]
    )
    return [dict(row) | {"aisle": AISLE_OF.get(row["grp"], "other")} for row in rows]


@api.post("/inventory", status_code=201)
def add_inventory(body: StockList, db: Db, me: Me) -> dict[str, int]:
    if body.receipt:
        get_manager(me)
        new = db.execute("INSERT OR IGNORE INTO receipts_handled VALUES ('maanbegroting', ?)", [body.receipt])
        if not new.rowcount:
            raise HTTPException(409, "already_done")
    for item in body.items:
        food = find_food(item.name, item.food)
        add_to_stock(db, me["kitchen_id"], item.name.strip(), food, item.qty, item.unit)
    return {"count": len(body.items)}


@api.patch("/inventory/{row_id}")
def change_inventory(row_id: RowId, body: StockChange, db: Db, me: Me) -> dict[str, bool]:
    in_kitchen(db, "inventory", row_id, me)
    if body.name:
        food = find_food(body.name)
        update(db, "inventory", row_id, {"name": body.name.strip(), "food": food.key, "grp": food.group})
    if body.unit:
        update(db, "inventory", row_id, {"unit": body.unit})
    if body.qty is not None:
        _set_stock(db, me, row_id, body.qty)
    return {"ok": True}


@api.delete("/inventory/{row_id}")
def delete_inventory(row_id: RowId, db: Db, me: Me) -> dict[str, bool]:
    _set_stock(db, me, row_id, 0)
    return {"ok": True}


@api.post("/receipts/scan")
def scan_receipt(file: UploadFile, db: Db, me: Me, request: Request) -> dict[str, Any]:
    data = read_file(file)
    settings: Settings = request.app.state.settings
    is_pdf = data.startswith(b"%PDF")
    # Without a token the receipt is still read, but on this machine.
    token = _spend_token(request, db, me)
    reader = request.app.state.reader if token else None
    try:
        result = scan(data, is_pdf, reader, me["language"], settings.ocr_languages)
    except Exception as error:  # pypdf and Tesseract raise their own
        accounts.give_back(db, token)
        db.commit()
        if isinstance(error, BadImage):
            raise HTTPException(415, "bad_image") from None
        log.warning("receipt could not be read: %r", error)
        raise HTTPException(422, "unreadable") from None
    if result["warning"]:  # the AI did not work
        accounts.give_back(db, token)
        db.commit()
    elif request.app.state.reader.available and not token:
        result["warning"] = "no_tokens_receipt"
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
def linked_receipts(db: Db, me: Me, request: Request) -> dict[str, Any]:
    """Receipts that were confirmed in Maanbegroting and not handled here yet. That app holds the
    manager's own finances, so nobody else gets to see them."""
    if not me["manager"]:
        return {"status": "off", "receipts": []}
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
def skip_receipt(ref: Annotated[str, PathParam(max_length=60)], db: Db, _: Manager) -> dict[str, bool]:
    db.execute("INSERT OR IGNORE INTO receipts_handled VALUES ('maanbegroting', ?)", [ref])
    return {"ok": True}


# --- Settings of one account --------------------------------------------------


class SettingsIn(BaseModel):
    name: Name | None = None
    language: Literal["nl", "en"] | None = None
    fridge_rule: Literal["nl", "us"] | None = None
    household: int | None = Field(default=None, ge=1, le=20)


@api.get("/settings")
def get_settings(db: Db, me: Me, request: Request) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    return {
        **{k: me[k] for k in ("name", "manager", "language", "fridge_rule", "household")},
        "tokens": accounts.tokens(db, me, settings.timezone),
        "reader": request.app.state.reader.name,
    }


@api.patch("/settings")
def change_settings(body: SettingsIn, db: Db, me: Me, request: Request) -> dict[str, Any]:
    values = body.model_dump(exclude_none=True)
    if name := values.pop("name", None):
        try:
            auth.rename(db, me["id"], name.strip())
        except auth.NameTaken:
            raise HTTPException(409, "name_taken") from None
    if values:
        update(db, "users", me["id"], values)
    return get_settings(db, get_me(request, db), request)


class PasswordChange(BaseModel):
    current: str = Field(min_length=1, max_length=256)
    new: NewPassword


@api.post("/settings/password")
def change_password(
    body: PasswordChange, db: Db, me: Me, request: Request, response: Response
) -> dict[str, bool]:
    """Logs out every other device."""
    try:
        correct = auth.check_password(db, me["name"], body.current, _visitor(request))
    except auth.TooMany:
        raise HTTPException(429, "too_many_attempts") from None
    if not correct:
        raise HTTPException(403, "wrong_password")
    auth.set_password(db, me["id"], body.new)
    _log_in(request, response, db, me["id"])
    return {"ok": True}


# --- All accounts, for the manager ------------------------------------------


@api.get("/notices")
def notices(db: Db, me: Me) -> dict[str, Any]:
    """The Android app asks for this now and then, to show a notification."""
    rows = db.execute("SELECT id, name FROM users WHERE active = 0 ORDER BY id") if me["manager"] else []
    return {"manager": bool(me["manager"]), "requests": [dict(row) for row in rows]}


@api.get("/accounts")
def list_accounts(db: Db, _: Manager, request: Request) -> list[dict[str, Any]]:
    zone = request.app.state.settings.timezone
    users = [dict(row) for row in db.execute("SELECT * FROM users ORDER BY active, id")]
    return [
        {
            **{k: u[k] for k in ("id", "name", "manager", "active", "created_at")},
            "tokens": accounts.tokens(db, u, zone),
            "kitchen_with": [
                {"id": o["id"], "name": o["name"]}
                for o in users
                if o["kitchen_id"] == u["kitchen_id"] and o["id"] != u["id"]
            ],
        }
        for u in users
    ]


class AccountChange(BaseModel):
    active: Literal[True] | None = None
    token_limit: int | None = Field(default=None, ge=0, le=100_000)  # null: no limit
    token_period: Literal["day", "week", "month"] | None = None
    kitchen_with: int | None = Field(default=None, ge=1, le=2**62)  # null: a kitchen of their own
    password: NewPassword | None = None


def _account(db: sqlite3.Connection, user_id: int, manager: dict[str, Any]) -> dict[str, Any]:
    row = db.execute("SELECT * FROM users WHERE id = ?", [user_id]).fetchone()
    if row is None:
        raise HTTPException(404, "not_found")
    if user_id == manager["id"]:
        raise HTTPException(422, "own_account")
    return dict(row)


@api.patch("/accounts/{user_id}")
def change_account(user_id: RowId, body: AccountChange, db: Db, manager: Manager) -> dict[str, bool]:
    user = _account(db, user_id, manager)
    given = body.model_fields_set
    if body.active:
        update(db, "users", user_id, {"active": 1})
    if "token_limit" in given:
        update(db, "users", user_id, {"token_limit": body.token_limit})
    if body.token_period:
        update(db, "users", user_id, {"token_period": body.token_period})
    if "kitchen_with" in given:
        if body.kitchen_with is None:
            accounts.own_kitchen(db, user)
        else:
            other = db.execute("SELECT * FROM users WHERE id = ?", [body.kitchen_with]).fetchone()
            if other is None:
                raise HTTPException(404, "not_found")
            accounts.share_kitchen(db, user, dict(other))
    if body.password:
        auth.set_password(db, user_id, body.password)
    return {"ok": True}


@api.delete("/accounts/{user_id}")
def delete_account(user_id: RowId, db: Db, manager: Manager) -> dict[str, bool]:
    """Also how a request for an account is turned down."""
    accounts.remove(db, _account(db, user_id, manager))
    return {"ok": True}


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


