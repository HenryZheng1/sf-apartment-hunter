import pytest

from backend.scam import score_listing

BASE = {"price": 3000, "description": "Sunny one-bedroom near the park.", "photos": ["a.jpg"], "contact_name": "Rosa", "contact_email": "rosa@flats.example"}


def level(**over):
    return score_listing({**BASE, **over}, median=3000)


def test_clean_listing_is_low():
    assert level() == (0, "low", [])


@pytest.mark.parametrize("text", [
    "Please wire the deposit to hold it.", "Send a Zelle payment today.", "Deposit by Venmo.", "Pay with gift cards.", "Pay in bitcoin for a discount.",
    "A deposit is required before viewing the unit.", "The owner is abroad for work.", "I can't show the unit right now.", "I will send the keys by mail.",
])
def test_automatic_high_rules(text):
    assert level(description=text)[1] == "high"


def test_price_bands():
    assert level(price=1700)[1] == "medium"                # below 60% of median alone: a warning, not hidden
    assert level(price=1700, description="Act fast, won't last!", photos=[])[1] == "high"  # low price plus other signals
    points, lvl, _ = level(price=2200)                     # 60-80% of median: +2
    assert (points, lvl) == (2, "low")
    assert level(price=2500)[0] == 0


def test_points_add_up_to_levels():
    dup = {"others": [{"price": 2000, "contact_email": "other@x.example"}]}
    assert level(dup_info=dup)[:2] == (3, "medium")                                   # +3
    assert level(dup_info=dup, price=2200)[:2] == (5, "high")                         # +3 +2
    assert level(dup_info={"near_identical": ["L001"]}, photos=[])[:2] == (4, "medium")  # +3 +1
    soft = level(photos=[], description="Act fast, text only on WhatsApp.")           # +1 +1 +1
    assert soft[:2] == (3, "medium")


def test_same_contact_cross_post_scores_nothing():
    dup = {"others": [{"price": 3050, "contact_email": "rosa@flats.example"}]}
    assert level(dup_info=dup)[0] == 0


def test_management_company_on_free_email():
    assert level(contact_name="Bay Property Management", contact_email="baypm@gmail.com")[0] == 1
