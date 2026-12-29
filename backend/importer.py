"""From a link, text or photos to a recipe.

With an AI reader everything goes through it, with the best source material that can be found.
Without one, recipe data in web pages works fully, and text works when it has a list of
ingredients followed by a method.
"""

import logging
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from PIL import Image

from backend.ai import CATEGORIES, AiError, Material, Reader
from backend.config import Settings
from backend.foods import find_food, parse_line
from backend.images import BadImage, as_jpeg, open_image, read_text, store
from backend.page import Page, clean, data_image, from_data
from backend.video import Downloader, VideoError, is_video_site
from backend.web import FetchError, check_public, download

log = logging.getLogger(__name__)

Step = Callable[[str], None]


class ImportFailed(Exception):
    """The message is a code the interface can translate."""


class Importer:
    def __init__(self, settings: Settings, reader: Reader):
        self._settings, self._reader = settings, reader

    def from_link(self, url: str, language: str, step: Step) -> dict[str, Any]:
        step("fetching")
        try:
            check_public(url)
            if is_video_site(url):
                recipe = self._video(url, language, step)
            else:
                recipe = self._page(url, language, step)
        except (FetchError, VideoError) as error:
            raise ImportFailed(str(error)) from None
        return recipe | {"source_url": url}

    def from_text(self, text: str, language: str, step: Step) -> dict[str, Any]:
        return self._read(Material(text), language, step)

    def from_photos(self, photos: list[bytes], language: str, step: Step) -> dict[str, Any]:
        try:
            images = [open_image(photo) for photo in photos]
        except BadImage:
            raise ImportFailed("bad_image") from None
        if self._reader.available:
            material = Material(images=[as_jpeg(image) for image in images])
        else:
            step("reading")
            languages = self._settings.ocr_languages
            material = Material("\n".join(read_text(image, languages) for image in images))
        recipe = self._read(material, language, step)
        return recipe | {"image": self._store(images[0])}

    # --- Sources ------------------------------------------------------------

    def _video(self, url: str, language: str, step: Step) -> dict[str, Any]:
        with Downloader(url, self._settings) as downloader:
            video = downloader.details()
            text = f"Title: {video.title}\n\nCaption:\n{video.caption}"
            if video.subtitles and self._reader.available:
                text += f"\n\nSpoken:\n{video.subtitles}"
            material = Material(text)
            if self._reader.available and not looks_complete(video.caption):
                step("watching")
                material.images = downloader.frames(video.seconds)
        try:
            recipe = self._read(material, language, step, title=video.title)
        except ImportFailed as error:
            if str(error) not in ("no_recipe", "needs_ai"):
                raise
            # "Full recipe on my website": follow the links in the caption.
            for link in video.links[:3]:
                if is_video_site(link):
                    continue
                try:
                    recipe = self._page(link, language, step)
                    break
                except (ImportFailed, FetchError):
                    continue
            else:
                raise
        return recipe | {"image": self._download_image(video.image_url) or recipe.get("image")}

    def _page(self, url: str, language: str, step: Step, follow: bool = True) -> dict[str, Any]:
        final, data, kind = download(url)
        if kind.startswith("image/"):
            return self.from_photos([data], language, step)
        page = Page(final, data.decode("utf-8", "replace"))
        if is_pinterest(final) and follow:
            if link := page.pinned_link():
                try:
                    return self._page(link, language, step, follow=False)
                except (ImportFailed, FetchError) as error:
                    log.info("the page behind the pin did not work: %s", error)
        if is_video_site(final):  # a short link
            return self._video(final, language, step)

        found = page.recipe_data()
        image = self._download_image((found and data_image(found)) or page.image)
        if found:
            plain = from_data(found)
            if not self._reader.available:
                return finish(plain, clean(found.get("description"))) | {"image": image}
            lines = [f"{i['qty'] or ''} {i['unit']} {i['name']} {i['note']}" for i in plain["ingredients"]]
            text = (
                f"{plain['title']}\nServings: {plain['servings'] or 'unknown'}\n"
                f"Minutes: {plain['minutes'] or 'unknown'}\n\nIngredients:\n"
                + "\n".join(lines)
                + "\n\nMethod:\n"
                + "\n".join(plain["steps"])
            )
            try:
                return self._read(Material(text), language, step) | {"image": image}
            except ImportFailed as error:
                log.info("keeping the recipe as it was on the page: %s", error)
                return finish(plain, "") | {"image": image}

        material = Material(f"{page.title}\n{page.description}\n\n{page.text}")
        if is_pinterest(final):  # the pin itself: its picture often is the recipe
            material.text = f"{page.title}\n{page.description}"
            if image and self._reader.available:
                with Image.open(self._settings.images_dir / image) as picture:
                    material.images = [as_jpeg(picture.convert("RGB"))]
        return self._read(material, language, step, title=page.title) | {"image": image}

    # --- Reading ------------------------------------------------------------

    def _read(self, material: Material, language: str, step: Step, title: str = "") -> dict[str, Any]:
        step("reading")
        if not self._reader.available:
            recipe = from_plain_text(material.text, title)
            if recipe is None:
                raise ImportFailed("needs_ai")
            return finish(recipe, "") | {"needs_check": 1}
        try:
            answer = self._reader.recipe(material, language)
        except AiError as error:
            if recipe := from_plain_text(material.text, title):
                return finish(recipe, "") | {"needs_check": 1}
            raise ImportFailed(str(error)) from None
        if not answer.get("is_recipe") or not answer.get("ingredients"):
            raise ImportFailed("no_recipe")
        return from_answer(answer)

    def _download_image(self, url: str | None) -> str | None:
        if not url:
            return None
        try:
            return self._store(open_image(download(url, 12_000_000)[1]))
        except (FetchError, BadImage):
            return None

    def _store(self, image: Image.Image) -> str:
        Path(self._settings.images_dir).mkdir(parents=True, exist_ok=True)
        return store(image, self._settings.images_dir)


def is_pinterest(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return bool(re.search(r"(^|\.)(pinterest\.[a-z.]+|pin\.it)$", host))


# --- Making a recipe of it --------------------------------------------------


def from_answer(answer: dict[str, Any]) -> dict[str, Any]:
    score = answer.get("reheat_score")
    recipe = finish(answer, str(answer.get("remarks") or ""))
    recipe["prep"] = {
        "reheat_score": score if score in (1, 2, 3, 4, 5) else None,
        "tip": str(answer.get("meal_prep_tip") or "")[:600],
    }
    return recipe | {"needs_check": int(bool(answer.get("guessed")))}


def finish(raw: dict[str, Any], notes: str) -> dict[str, Any]:
    """The same checks for every source, so nothing odd ends up in the database."""
    ingredients = [tidy_ingredient(i) for i in raw["ingredients"][:80] if i.get("name")]
    steps = [str(s).strip()[:2000] for s in raw["steps"][:60] if str(s).strip()]
    title = clean(raw.get("title"))[:160] or "?"
    category = raw.get("category")
    if category not in CATEGORIES:
        category = guess_category(" ".join([title, *steps]))
    return {
        "title": title,
        "category": category,
        "servings": min(max(int(raw.get("servings") or 2), 1), 50),
        "minutes": min(int(raw.get("minutes") or 0), 6000) or None,
        "ingredients": ingredients,
        "steps": steps,
        "prep": {},
        "notes": notes[:2000],
        "needs_check": 0,
        "image": None,
        "source_url": None,
    }


def tidy_ingredient(item: dict[str, Any]) -> dict[str, Any]:
    name = str(item["name"]).strip()[:120]
    food = find_food(name, str(item.get("food") or ""))
    try:
        qty = float(item.get("qty") or 0)
    except (TypeError, ValueError):
        qty = 0
    return {
        "qty": round(qty, 3) if 0 < qty < 100_000 else None,
        "unit": str(item.get("unit") or "")[:12],
        "name": name,
        "food": food.key,
        "group": food.group,
        "note": str(item.get("note") or "").strip()[:200],
    }


_CATEGORY_WORDS = {
    "airfryer": r"air ?-?fryer",
    "instant_pot": r"instant ?-?pot|instapot|multi ?cooker|pressure cook|snelkookpan",
    "deep_fry": r"deep[- ]?fr(?:y|ied)|frituur|frituren",
    "microwave": r"microwave|magnetron",
    "oven": r"\boven\b|\bbake\b|preheat|voorverwarm",
    "stove": r"\bpan\b|koekenpan|skillet|saucepan|simmer|boil|\bkook\b|kook de|pruttel|bakpan|wok|fornuis",
}


def guess_category(text: str) -> str:
    found = [c for c, words in _CATEGORY_WORDS.items() if re.search(words, text, re.I)]
    if not found:
        return "raw"
    # An air fryer recipe also mentions preheating, so the special appliances go first.
    return "mix" if {"oven", "stove"} <= set(found) and len(found) == 2 else found[0]


_INGREDIENTS = re.compile(r"^\W*(ingredi[eë]nt(?:en|s)?|wat heb je nodig|benodigdheden|you'?ll need)\b", re.I)
_METHOD = re.compile(
    r"^\W*(bereiding\w*|instructies|instructions|directions|method|werkwijze|zo maak je|stappen|steps|"
    r"preparation|how to make)\b",
    re.I,
)


def from_plain_text(text: str, title: str = "") -> dict[str, Any] | None:
    """A caption or scan with headings, or else at least a run of lines with amounts."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    start = next((i for i, line in enumerate(lines) if _INGREDIENTS.match(line)), None)
    method = next((i for i, line in enumerate(lines) if _METHOD.match(line) and i > (start or 0)), None)
    if start is not None and method is not None:
        items, steps = lines[start + 1 : method], lines[method + 1 :]
    else:
        amounts = [i for i, line in enumerate(lines) if _has_amount(line)]
        if len(amounts) < 3:
            return None
        items = [lines[i] for i in amounts]
        steps = lines[(method if method is not None else amounts[-1]) + 1 :]
    steps = [re.sub(r"^\W*(?:stap|step)?\s*\d+\s*[.):]\s*", "", s, flags=re.I) for s in steps]
    steps = [s for s in steps if not re.fullmatch(r"(#\S+\s*)+", s)]
    if len(items) < 2 or not steps:
        return None
    first = title or re.sub(r"^Title:\s*", "", lines[0])
    servings = re.search(r"\b(\d{1,2})\s*(?:personen|pers\b|porties|servings|people)", text, re.I)
    return {
        "title": first if not _INGREDIENTS.match(first) else "?",
        "servings": int(servings[1]) if servings else 0,
        "ingredients": [parse_line(item) for item in items],
        "steps": steps,
    }


def _has_amount(line: str) -> bool:
    item = parse_line(line)
    return bool(item["qty"] and item["unit"] and len(line) < 80)


def looks_complete(caption: str) -> bool:
    """Enough in the caption, so the video itself does not have to be downloaded."""
    amounts = sum(_has_amount(line) for line in caption.splitlines())
    return amounts >= 4 and len(caption) > 500
