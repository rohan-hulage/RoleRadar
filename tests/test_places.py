import pytest

from roleradar.places import city_name, is_in, place_rank


@pytest.mark.parametrize(
    ("place", "rank"),
    [
        ("Pune, Maharashtra, India", 0), ("Bangalore", 1), ("Remote - India", 1), ("Remote", 1), (None, 1),
        ("Worldwide (Remote)", 1), ("Berlin", None), ("Remote - US", None), ("London; Pune", 0),
        ("Indianapolis", None),
    ],
)  # fmt: skip
def test_places_for_someone_in_pune(place, rank):
    assert place_rank(place, ["Pune"]) == rank


@pytest.mark.parametrize(("typed", "city"), [("Hydrabad", "Hyderabad"), ("Kocchi", "Kochi"), ("Bangalore", "Bangalore"), ("Oslo", "Oslo")])
def test_misspelled_cities_are_understood(typed, city):
    assert city_name(typed) == city and is_in(f"{city}, somewhere", typed)


def test_the_places_you_choose_are_followed():
    chosen = ["Pune", "Bangalore"]
    assert place_rank("Bengaluru, Karnataka", chosen, only=True) == 0
    assert place_rank("Delhi", chosen, only=True) is None and place_rank("Delhi", chosen) == 1
    assert place_rank("Delhi (Remote)", chosen, only=True) == place_rank("India", chosen, only=True) == 1


def test_nothing_is_ruled_out_when_the_country_is_not_known():
    assert place_rank("Manchester", ["London"]) == 1
    assert place_rank("Manchester", []) == 1
