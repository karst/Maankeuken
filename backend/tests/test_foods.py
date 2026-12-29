import pytest

from backend.foods import convert, find_food, pack_amount, parse_line, to_base


@pytest.mark.parametrize(
    ("text", "key", "amount"),
    [
        ("500 g kipfilet, in blokjes", "chicken breast", (500, "g")),
        ("2 el olijfolie", "oil", (30, "ml")),
        ("1½ ui", "onion", (1.5, "pcs")),
        ("1 blik tomatenblokjes", "canned tomatoes", (400, "g")),
        ("2-3 teentjes knoflook", "garlic", (3, "pcs")),
        ("1 bol knoflook", "garlic", (10, "pcs")),
        ("2 zalmfilets (à 125 g)", "salmon", (2, "pcs")),
        ("1,5 l melk", "milk", (1500, "ml")),
        ("snufje zout", "salt", None),
    ],
)
def test_lines(text, key, amount):
    item = parse_line(text)
    food = find_food(item["name"])
    assert food.key == key
    assert to_base(item["qty"], item["unit"], food) == amount


def test_same_food_in_two_languages():
    assert find_food("AH Kipfilet 500g") == find_food("chicken breasts")
    assert find_food("rode ui").key == "onion"
    assert find_food("knoflookpoeder").key == "spices"
    assert find_food("zoete aardappel").key == "sweet potato"


def test_unknown_food_keeps_its_own_name():
    assert find_food("AH Kimchi 300g").key == "kimchi"
    assert find_food("Zeldzaam ding", "chicken breast").key == "chicken breast"


def test_pieces_and_grams():
    assert convert(2, "pcs", "g", find_food("ui")) == 200
    assert convert(500, "g", "pcs", find_food("kimchi")) is None


@pytest.mark.parametrize(
    ("name", "count", "expected"),
    [
        ("KIPFILET 500G", 2, (1000, "g", False)),
        ("COLA 6X330ML", 1, (1980, "ml", False)),
        ("EIEREN 10 STUKS", 1, (10, "pcs", False)),
        ("BASMATIRIJST", 1, (1000, "g", True)),
        ("PAPRIKA", 3, (3, "pcs", False)),
    ],
)
def test_receipt_packs(name, count, expected):
    assert pack_amount(name, count, find_food(name)) == expected
