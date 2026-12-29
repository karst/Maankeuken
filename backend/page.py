"""Finds the recipe in a web page. Most recipe sites describe it in schema.org data."""

import html
import json
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

from backend.foods import parse_line

_SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header", "form", "iframe"}
_BLOCKS = {"p", "li", "br", "h1", "h2", "h3", "h4", "div", "tr", "section"}


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.data: list[str] = []
        self.meta: dict[str, str] = {}
        self.text: list[str] = []
        self.title = ""
        self._skip = 0
        self._in = ""

    def handle_starttag(self, tag: str, attrs: list) -> None:
        values = {k: v or "" for k, v in attrs}
        if tag == "meta" and (key := values.get("property") or values.get("name")):
            self.meta.setdefault(key.lower(), values.get("content", ""))
        if tag == "script" and "json" in values.get("type", ""):
            self._in = "data"
            self.data.append("")
        elif tag == "title":
            self._in = "title"
        if tag in _SKIP:
            self._skip += 1
        if tag in _BLOCKS:
            self.text.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP and self._skip:
            self._skip -= 1
        if tag in ("script", "title"):
            self._in = ""

    def handle_data(self, data: str) -> None:
        if self._in == "data":
            self.data[-1] += data
        elif self._in == "title":
            self.title += data
        elif not self._skip:
            self.text.append(data)


class Page:
    def __init__(self, url: str, source: str):
        parser = _Page()
        parser.feed(source)
        self.url, self.source, self.meta = url, source, parser.meta
        self.title = parser.meta.get("og:title") or parser.title.strip()
        self.description = parser.meta.get("og:description") or parser.meta.get("description", "")
        self.text = re.sub(r"\s*\n\s*", "\n", re.sub(r"[ \t]+", " ", "".join(parser.text))).strip()
        self._data = parser.data

    @property
    def image(self) -> str | None:
        address = self.meta.get("og:image")
        return urljoin(self.url, address) if address else None

    def recipe_data(self) -> dict[str, Any] | None:
        for block in self._data:
            try:
                data = json.loads(block, strict=False)
            except ValueError:
                continue
            if found := _find_recipe(data):
                return found
        return None

    def pinned_link(self) -> str | None:
        """Where a pin on Pinterest points to."""
        if see := self.meta.get("og:see_also") or self.meta.get("pinterestapp:source"):
            return see
        for match in re.finditer(r'"link"\s*:\s*("https?:[^"]{8,2000}")', self.source):
            try:
                link = json.loads(match[1])
            except ValueError:
                continue
            host = urlsplit(link).hostname or ""
            if not re.search(r"(^|\.)(pinterest\.[a-z.]+|pinimg\.com|pin\.it)$", host):
                return link
        return None


def _find_recipe(data: Any, depth: int = 0) -> dict[str, Any] | None:
    if depth > 6:
        return None
    if isinstance(data, list):
        return next((r for item in data if (r := _find_recipe(item, depth + 1))), None)
    if isinstance(data, dict):
        kinds = data.get("@type")
        if "Recipe" in (kinds if isinstance(kinds, list) else [kinds]) and data.get(
            "recipeIngredient"
        ):
            return data
        return next(
            (r for v in data.values() if isinstance(v, dict | list) if (r := _find_recipe(v, depth + 1))),
            None,
        )
    return None


def clean(value: Any) -> str:
    text = re.sub(r"<[^>]+>", " ", html.unescape(html.unescape(str(value or ""))))
    return re.sub(r"\s+", " ", text).strip()


def from_data(data: dict[str, Any]) -> dict[str, Any]:
    """schema.org data in the shape the rest of the app uses."""
    lines = data["recipeIngredient"]
    lines = [lines] if isinstance(lines, str) else lines
    servings = re.search(r"\d+", clean(_first(data.get("recipeYield"))))
    return {
        "title": clean(data.get("name")),
        "servings": int(servings[0]) if servings else 0,
        "minutes": _minutes(data.get("totalTime"))
        or _minutes(data.get("cookTime")) + _minutes(data.get("prepTime")),
        "ingredients": [parse_line(clean(line)) for line in lines if clean(line)],
        "steps": _steps(data.get("recipeInstructions")),
    }


def data_image(data: dict[str, Any]) -> str | None:
    image = _first(data.get("image"))
    return image.get("url") if isinstance(image, dict) else image


def _first(value: Any) -> Any:
    return (value[0] if value else None) if isinstance(value, list) else value


def _minutes(duration: Any) -> int:
    match = re.fullmatch(
        r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:[\d.]+S)?)?", str(duration or "").upper()
    )
    if not match:
        return 0
    days, hours, minutes = (int(part or 0) for part in match.groups())
    return days * 1440 + hours * 60 + minutes


def _steps(value: Any) -> list[str]:
    if isinstance(value, str):
        text = re.sub(r"</(li|p)>|<br\s*/?>", "\n", html.unescape(value))
        return [step for part in text.splitlines() if (step := clean(part))]
    steps = []
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, dict):
            if "itemListElement" in item:
                steps += _steps(item["itemListElement"])
            elif step := clean(item.get("text") or item.get("name")):
                steps.append(step)
        elif step := clean(item):
            steps.append(step)
    return steps
