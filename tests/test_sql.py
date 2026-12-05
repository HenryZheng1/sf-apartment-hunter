from backend.models import Filters
from backend.tools import SearchArgs, build_search_sql, search_listings


def test_sql_is_parameterized():
    f = Filters(min_price=1500, max_price=3000, beds=[0, 1], min_baths=1, neighborhoods=["Mission", "SoMa"])
    sql, params = build_search_sql(f)
    assert params == [1500, 3000, 0, 1, 1, "Mission", "SoMa"]
    assert sql.count("?") == len(params)
    for value in ("1500", "3000", "Mission", "SoMa"):
        assert value not in sql  # values only travel as bound parameters


def test_high_risk_is_excluded_by_default():
    sql, _ = build_search_sql(Filters())
    assert "scam_level != 'high'" in sql
    assert "scam_level = 'high'" in build_search_sql(Filters(), level="high")[0]


def test_hostile_text_cannot_reach_the_sql():
    # A neighborhood must match a known name, so this never gets as far as the query builder.
    import pytest
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        Filters(neighborhoods=["Mission'; DROP TABLE listings;--"])


def test_search_results_respect_filters_on_fixture_db():
    f = Filters(max_price=2500, beds=[0], neighborhoods=["Mission", "SoMa"])
    listings = search_listings(SearchArgs(filters=f))["listings"]
    assert listings
    assert all(l["price"] <= 2500 and l["beds"] == 0 and l["neighborhood"] in ("Mission", "SoMa") and l["scam_level"] != "high" for l in listings)
