from backend.models import Filters
from backend.ranking import rank


def listing(i, price, minutes=None, semantic=None, pct=0.0):
    l = {"id": i, "price": price, "beds": 1, "zip": "94110",
         "building": {"eviction_pct": pct, "complaint_pct": pct, "crime_pct": pct}}
    if minutes is not None:
        l["commute"] = {"minutes": minutes}
    if semantic is not None:
        l["semantic"] = semantic
    return l


def median(_):
    return 3000


def test_weights_renormalize_when_components_are_missing():
    ranked = rank([listing("a", 1500)], Filters(max_price=3000), median)
    comps = ranked[0]["score"]["components"]
    assert set(comps) == {"price", "building", "safety"}
    assert abs(sum(c["weight"] for c in comps.values()) - 1) < 0.01
    assert abs(comps["price"]["weight"] - 25 / 55) < 0.01
    assert ranked[0]["score"]["total"] == 1.0


def test_component_rules():
    f = Filters(max_price=3000, commute={"place": "Caltrain", "max_minutes": 20}, soft="bright")
    a, b = rank([listing("a", 3000, minutes=20, semantic=0.1, pct=1.0), listing("b", 1500, minutes=0, semantic=0.6)], f, median)
    assert a["id"] == "b" and a["score"]["total"] == 1.0
    assert b["score"]["total"] == 0.0
    assert set(a["score"]["components"]) == {"price", "commute", "semantic", "building", "safety"}


def test_importance_changes_the_order():
    cheap_far, pricey_near = listing("cheap", 1800, minutes=18), listing("near", 2900, minutes=2)
    base = Filters(max_price=3000, commute={"place": "Caltrain", "max_minutes": 20})
    price_first = rank([dict(cheap_far), dict(pricey_near)], base.model_copy(update={"importance": {"price": "high", "commute": "low"}}), median)
    commute_first = rank([dict(cheap_far), dict(pricey_near)], base.model_copy(update={"importance": {"commute": "high", "price": "low"}}), median)
    assert price_first[0]["id"] == "cheap" and commute_first[0]["id"] == "near"


def test_ties_break_by_price_and_order_is_deterministic():
    f = Filters()  # no max price: price scored against the median
    ls = [listing("b", 3000), listing("a", 3000), listing("c", 2999)]
    first = [l["id"] for l in rank([dict(l) for l in ls], f, median)]
    assert first == [l["id"] for l in rank([dict(l) for l in reversed(ls)], f, median)]
    assert first[0] == "c" and first[1:] == ["a", "b"]
