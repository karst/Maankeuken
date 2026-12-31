import pytest
from fastapi.testclient import TestClient

from backend.config import Settings
from backend.main import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(_env_file=None, data_dir=tmp_path, public_base_url="https://testserver")


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    with TestClient(app, base_url="https://testserver") as client:
        assert client.post("/api/auth/setup", json={"name": "Karst", "password": "correct horse"}).status_code == 200
        yield client


CURRY = {
    "title": "Kipcurry",
    "category": "stove",
    "servings": 2,
    "minutes": 30,
    "ingredients": [
        {"qty": 300, "unit": "g", "name": "kipfilet"},
        {"qty": 2, "unit": "", "name": "uien"},
        {"qty": 150, "unit": "g", "name": "basmatirijst"},
        {"qty": 1, "unit": "blik", "name": "kokosmelk"},
        {"qty": None, "unit": "", "name": "zout"},
    ],
    "steps": ["Bak de kip.", "Voeg de rest toe."],
}


@pytest.fixture
def curry(client):
    return client.post("/api/recipes", json=CURRY).json()
