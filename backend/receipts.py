"""Receipts: from a photo or PDF to products for the inventory. The rules for reading the text
are those of Maanbegroting."""

import io
import re
from typing import Any

from pypdf import PdfReader

from backend.ai import AiError, Material, Reader
from backend.foods import find_food, pack_amount
from backend.images import as_jpeg, open_image, read_text

_AMOUNT = r"-?\d+(?:[.,]\d{3})*[.,]\d{2}-?"
_ITEM_LINE = re.compile(
    rf"""^\s*
    (?:(?P<weight>\d+[.,]\d{{1,3}})\s*kg\s+ | (?P<count>\d{{1,3}})\s*(?:x\s*)?\s+)?
    (?P<name>\S.*?)\s+
    (?:€?\s*{_AMOUNT}\s+)?
    €?\s*(?P<amount>{_AMOUNT})
    (?:\s+[A-Z%*]{{1,2}})?\s*$
    """,
    re.VERBOSE | re.IGNORECASE,
)
_END = re.compile(r"^\s*(?:totaal|total|te betalen|amount due)\b", re.I)
_NOT_AN_ITEM = re.compile(
    r"^[\W_]*(?:\d+\s+)?[\W_]*(?:sub\s?-?tota+l|btw|vat|pin|kaart|contant|wisselgeld|uw voordeel)"
    r"|\b(?:bonus|korting|actie|discount|voordeel|zegels|statiegeld)\b",
    re.I,
)


def parse_text(text: str) -> list[dict[str, Any]]:
    items = []
    for line in text.splitlines():
        if _END.match(line):
            if items:
                break
            continue
        match = _ITEM_LINE.match(line)
        if not match or _NOT_AN_ITEM.search(line) or match["amount"].strip("-") != match["amount"]:
            continue
        if match["weight"]:
            items.append({"name": match["name"], "count": 1, "size": f"{match['weight']} kg"})
        else:
            items.append({"name": match["name"], "count": float(match["count"] or 1), "size": ""})
    return items


def tidy_name(name: str) -> str:
    """ "AH KIPFILET 500G" is just "Kipfilet" in the inventory."""
    if not name.isupper():
        return name
    short = re.sub(r"^AH\s+|\s+\d+(?:[.,]\d+)?\s*(?:KG|GR?|ML|CL|LT?R?)$", "", name).strip()
    return (short or name).capitalize()


def propose(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What each product would add to the inventory, for the user to check."""
    result = []
    for item in items:
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        food = find_food(name, str(item.get("food") or ""))
        count = float(item.get("count") or 1)
        qty, unit, guessed = pack_amount(f"{name} {item.get('size') or ''}", count, food)
        result.append(
            {
                "name": tidy_name(name),
                "food": food.key,
                "qty": round(qty, 1),
                "unit": unit,
                "guessed": guessed,
                "keep": item.get("edible", True) and food.group != "household",
            }
        )
    return result


def scan(data: bytes, is_pdf: bool, reader: Reader, language: str, ocr: str) -> dict[str, Any]:
    if is_pdf:
        text = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages[:10])
        material = Material(text)
    else:
        image = open_image(data)
        material = Material(images=[as_jpeg(image, 2000)])
        text = ""
    warning = None
    if reader.available:
        try:
            return {"items": propose(reader.receipt(material, language)), "warning": None}
        except AiError as error:
            warning = str(error)  # reading it here still beats nothing
    if not is_pdf:
        text = read_text(image, ocr)
    return {"items": propose(parse_text(text)), "warning": warning}
