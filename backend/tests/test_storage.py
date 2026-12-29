from backend.storage import advise


def recipe(category, *names, **prep):
    return {"category": category, "ingredients": [{"name": n} for n in names], "prep": prep}


def test_stew_is_cooked_ahead():
    advice = advise(recipe("stove", "runderlappen", "ui"))
    assert (advice["verdict"], advice["cooked_days"], advice["freezer_months"]) == ("cook_ahead", 2, 3)
    assert advise(recipe("stove", "runderlappen"), "us")["cooked_days"] == 3


def test_fried_chicken_is_prepped_raw_for_one_day():
    advice = advise(recipe("deep_fry", "ui", "kipfilet", "paneermeel"))
    assert (advice["verdict"], advice["raw_days"], advice["raw_limit"]) == ("prep_raw", 1, "kipfilet")


def test_breaded_food_from_the_airfryer_is_better_fresh():
    assert advise(recipe("airfryer", "kipfilet", "panko"))["verdict"] == "prep_raw"
    assert advise(recipe("airfryer", "wraps", "kipfilet"))["verdict"] == "cook_ahead"


def test_raw_fish_is_eaten_at_once():
    advice = advise(recipe("raw", "zalm", "sushirijst"))
    assert (advice["verdict"], advice["cooked_days"], advice["raw_days"]) == ("fresh", 0, 0)


def test_reader_decides_on_taste_but_never_on_days():
    advice = advise(recipe("stove", "kipfilet", reheat_score=1, cooked_days=9))
    assert advice["verdict"] == "prep_raw"
    assert advice["cooked_days"] == 2
