import io
import json
import time

import httpx2 as httpx
import pytest
from PIL import Image
from pydantic import SecretStr

from backend import importer as importer_module
from backend.ai import Reader
from backend.config import Settings
from backend.importer import Importer, ImportFailed, guess_category
from backend.receipts import parse_text, propose
from backend.video import Video, is_video_site, subtitle_text
from backend.web import FetchError, check_public

PAGE = """<html><head><title>Site</title><script type="application/ld+json">
{"@graph":[{"@type":"WebPage"},{"@type":["Recipe"],"name":"Ovenzalm &amp; citroen","recipeYield":["4","4 porties"],
"totalTime":"PT1H5M","recipeIngredient":["4 zalmfilets","1 citroen, in plakjes","2 el olijfolie"],
"recipeInstructions":[{"@type":"HowToSection","itemListElement":[{"@type":"HowToStep","text":"Verwarm de oven voor op 200 °C."}]},
{"@type":"HowToStep","text":"Bak 15 min."}]}]}</script></head><body><nav>menu</nav><p>Hallo</p></body></html>"""

ANSWER = {
    "is_recipe": True, "title": "Pasta", "category": "stove", "servings": 2, "minutes": 20,
    "ingredients": [{"qty": 200, "unit": "g", "name": "pasta", "food": "pasta", "note": ""}],
    "steps": ["Kook."], "reheat_score": 4, "meal_prep_tip": "Bewaar de saus apart.",
    "guessed": True, "remarks": "Hoeveelheden geschat.",
}  # fmt: skip

CAPTION = """Snelle wraps uit de airfryer!
Voor 4 personen
Ingrediënten:
- 4 wraps
- 200 g kipfilet
- 1 paprika
Bereiding:
1. Snijd alles.
2. Airfryer 8 min op 180.
#airfryer #wraps"""


def step(_):
    pass


def claude(answer, seen=None):
    def handle(request):
        if seen is not None:
            seen.append(json.loads(request.content))
        return httpx.Response(200, json={"content": [{"type": "text", "text": json.dumps(answer)}]})

    settings = Settings(_env_file=None, anthropic_api_key=SecretStr("k"))
    return Reader(settings, httpx.MockTransport(handle))


@pytest.fixture
def pages(monkeypatch):
    """Pretend internet: address to (final address, body, type)."""
    known = {}

    def download(url, max_bytes=0):
        if url not in known:
            raise FetchError("not_reachable")
        return known[url]

    monkeypatch.setattr(importer_module, "download", download)
    monkeypatch.setattr(importer_module, "check_public", lambda url: None)
    return known


@pytest.fixture
def video(monkeypatch):
    class Fake:
        result = Video()
        frame_calls = 0

        def __init__(self, *_):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def details(self):
            return Fake.result

        def frames(self, seconds):
            Fake.frame_calls += 1
            return [b"jpeg"]

    monkeypatch.setattr(importer_module, "Downloader", Fake)
    return Fake


def test_recipe_page_without_ai(settings, pages):
    pages["https://x.nl/r"] = ("https://x.nl/r", PAGE.encode(), "text/html")
    recipe = Importer(settings, Reader(settings)).from_link("https://x.nl/r", "nl", step)
    assert recipe["title"] == "Ovenzalm & citroen"
    assert (recipe["servings"], recipe["minutes"], recipe["category"]) == (4, 65, "oven")
    assert recipe["steps"] == ["Verwarm de oven voor op 200 °C.", "Bak 15 min."]
    assert recipe["ingredients"][1]["note"] == "in plakjes"


def test_pin_leads_to_the_recipe(settings, pages):
    pin = b'<title>Pin</title><script>{"link":"https://www.pinterest.com/a/","x":{"link":"https:\\/\\/x.nl\\/r"}}</script>'
    pages["https://pin.it/abc"] = ("https://nl.pinterest.com/pin/1/", pin, "text/html")
    pages["https://x.nl/r"] = ("https://x.nl/r", PAGE.encode(), "text/html")
    recipe = Importer(settings, Reader(settings)).from_link("https://pin.it/abc", "nl", step)
    assert recipe["title"] == "Ovenzalm & citroen"
    assert recipe["source_url"] == "https://pin.it/abc"


def test_video_caption_without_ai(settings, pages, video):
    video.result = Video(title="Wraps", caption=CAPTION)
    recipe = Importer(settings, Reader(settings)).from_link("https://vm.tiktok.com/x", "nl", step)
    assert (recipe["title"], recipe["servings"], recipe["category"]) == ("Wraps", 4, "airfryer")
    assert [i["name"] for i in recipe["ingredients"]] == ["wraps", "kipfilet", "paprika"]
    assert recipe["steps"] == ["Snijd alles.", "Airfryer 8 min op 180."]
    assert recipe["needs_check"]


def test_video_with_ai_looks_at_the_pictures(settings, pages, video):
    seen = []
    video.result = Video(title="Pasta", caption="lekker!", subtitles="kook de pasta", seconds=30)
    recipe = Importer(settings, claude(ANSWER, seen)).from_link("https://youtube.com/shorts/x", "nl", step)
    content = seen[0]["messages"][0]["content"]
    assert [part["type"] for part in content] == ["image", "text"]
    assert "kook de pasta" in content[1]["text"]
    assert recipe["needs_check"] and recipe["notes"] == "Hoeveelheden geschat."
    assert recipe["prep"] == {"reheat_score": 4, "tip": "Bewaar de saus apart."}


def test_video_that_refers_to_a_website(settings, pages, video):
    video.result = Video(title="Zalm", caption="Recept: https://x.nl/r", links=["https://x.nl/r"])
    pages["https://x.nl/r"] = ("https://x.nl/r", PAGE.encode(), "text/html")
    recipe = Importer(settings, Reader(settings)).from_link("https://instagram.com/reel/x", "nl", step)
    assert recipe["title"] == "Ovenzalm & citroen"


def test_no_recipe(settings, pages, video):
    video.result = Video(caption="mijn kat")
    with pytest.raises(ImportFailed, match="no_recipe"):
        Importer(settings, claude(ANSWER | {"is_recipe": False})).from_link("https://tiktok.com/x", "nl", step)
    with pytest.raises(ImportFailed, match="needs_ai"):
        Importer(settings, Reader(settings)).from_link("https://tiktok.com/x", "nl", step)


def test_photo_through_the_api(client, app):
    app.state.importer = Importer(app.state.settings, claude(ANSWER))
    file = io.BytesIO()
    Image.new("RGB", (900, 600), "red").save(file, "PNG")
    job = client.post("/api/imports/photos", files={"files": ("a.png", file.getvalue())}).json()
    for _ in range(100):
        job = client.get(f"/api/imports/{job['id']}").json()
        if job["status"] != "working":
            break
        time.sleep(0.05)
    assert job["status"] == "done"
    recipe = client.get(f"/api/recipes/{job['recipe_id']}").json()
    assert recipe["title"] == "Pasta"
    assert client.get(f"/api/images/{recipe['image']}").headers["content-type"] == "image/webp"


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1/", "http://192.168.1.1/", "http://[::1]/", "file:///etc/passwd", "http://1.1.1.1:22/"],
)
def test_home_network_is_out_of_reach(url):
    with pytest.raises(FetchError):
        check_public(url)


def test_helpers():
    assert is_video_site("https://vm.tiktok.com/ZM/") and not is_video_site("https://nottiktok.com/")
    vtt = "WEBVTT\n\n00:00.000 --> 00:01.000\nsnij de ui\n\n00:01.000 --> 00:02.000\nsnij de ui\nbak <c>hem</c>"
    assert subtitle_text(vtt) == "snij de ui bak hem"
    assert guess_category("Airfryer voorverwarmen in de oven") == "airfryer"
    assert guess_category("Meng de sla") == "raw"


def test_receipt_text():
    items = propose(
        parse_text(
            "AANTAL OMSCHRIJVING PRIJS BEDRAG\n1 AH KIPFILET 500G 5,49 B\n2 PAPRIKA 0,89 1,78\n"
            "0,652 kg BANANEN 1,79 1,17\n1 STATIEGELD 0,15\n1 AFWASMIDDEL 1,29\n_ 5 SUBTOTAAL 9,88\n"
            "BONUS KIPFILET -1,00\nTOTAAL 8,88\nPIN 8,88"
        )
    )
    assert items[0]["name"] == "Kipfilet"
    assert [(i["food"], i["qty"], i["unit"], i["keep"]) for i in items] == [
        ("chicken breast", 500, "g", True),
        ("bell pepper", 2, "pcs", True),
        ("banana", 652, "g", True),
        ("household", 1, "pcs", False),
    ]


def test_linked_receipts(app, client):
    app.state.settings.maanbegroting_url = "http://budget:8000"
    app.state.settings.maanbegroting_token = SecretStr("t" * 32)

    def handle(request):
        assert request.headers["authorization"] == f"Bearer {'t' * 32}"
        items = [{"name": "MELK 1L", "quantity": 2}, {"name": "BANANEN", "quantity": 0.652}]
        receipt = {"id": 5, "date": "2026-12-20", "shop": "Albert Heijn", "items": items}
        return httpx.Response(200, json={"receipts": [receipt]})

    app.state.link_transport = httpx.MockTransport(handle)
    found = client.get("/api/receipts/linked").json()
    assert found["status"] == "on"
    assert [i["qty"] for i in found["receipts"][0]["items"]] == [2000, 652]
    client.post("/api/receipts/linked/5/skip")
    assert client.get("/api/receipts/linked").json()["receipts"] == []
