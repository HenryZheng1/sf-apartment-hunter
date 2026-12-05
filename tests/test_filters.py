import pytest
from pydantic import ValidationError

from backend.models import Filters, ParsedQuery
from backend.memory import merge


def test_valid_filters_and_neighborhood_aliases():
    f = Filters(max_price=3000, beds=[1, 0, 1], neighborhoods=["soma", "The Mission"])
    assert f.beds == [0, 1]
    assert f.neighborhoods == ["SoMa", "Mission"]


@pytest.mark.parametrize("bad", [
    {"max_price": 1}, {"max_price": 50000}, {"min_price": 299}, {"beds": [7]}, {"beds": [-1]},
    {"neighborhoods": ["Atlantis"]}, {"commute": {"place": "Caltrain", "max_minutes": 0}},
    {"commute": {"place": "Caltrain", "max_minutes": 500}}, {"commute": {"place": "Caltrain", "max_minutes": 10, "mode": "teleport"}},
    {"importance": {"vibes": "high"}}, {"importance": {"price": "extreme"}},
])
def test_out_of_bounds_values_are_rejected(bad):
    with pytest.raises(ValidationError):
        Filters.model_validate(bad)


def test_min_above_max_is_a_problem_not_a_crash():
    f = Filters(min_price=4000, max_price=2000)
    assert f.problems() and "minimum" in f.problems()[0]
    assert Filters(min_price=2000, max_price=4000).problems() == []


def test_new_values_override_the_profile():
    profile = Filters(max_price=2000, beds=[0], neighborhoods=["Mission"])
    raw, _ = merge(profile, ParsedQuery(max_price=3500))
    assert Filters.model_validate(raw) == Filters(max_price=3500, beds=[0], neighborhoods=["Mission"])


def test_clear_removes_a_field_and_commute_gets_a_default():
    profile = Filters(max_price=2000, neighborhoods=["Mission"])
    raw, notes = merge(profile, ParsedQuery(clear=["neighborhoods"], commute_place="Caltrain"))
    f = Filters.model_validate(raw)
    assert f.neighborhoods is None and f.commute.max_minutes == 30 and notes
