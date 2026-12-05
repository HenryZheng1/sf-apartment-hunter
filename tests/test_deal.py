"""get_deal_rating: rent compared with the median for the same size and ZIP."""
import uuid

from backend import agent, db, tools


def rate(ids):
    db.ensure_db()
    return tools.get_deal_rating(tools.DealArgs(listing_ids=ids))["ratings"]


def test_labels_follow_the_distance_from_the_median():
    db.ensure_db()
    with db.connect() as c:
        ids = [r["id"] for r in c.execute("SELECT id FROM listings WHERE id LIKE 'L%' ORDER BY id LIMIT 30")]
    ratings = rate(ids)
    assert len(ratings) == len(ids)
    for r in ratings.values():
        if r["label"] == "unknown":
            continue
        pct = r["pct_vs_median"]
        assert r["comparables"] >= 1 and r["median"] > 0 and r["summary"]
        if r["label"] == "good":
            assert pct <= -tools.DEAL_BAND
        elif r["label"] == "high":
            assert pct >= tools.DEAL_BAND
        elif r["label"] == "fair":
            assert abs(pct) < tools.DEAL_BAND


def test_a_scam_priced_listing_is_never_called_a_good_deal():
    db.ensure_db()
    with db.connect() as c:
        ids = [r["id"] for r in c.execute("SELECT id FROM listings WHERE scam_level = 'high' LIMIT 30")]
    assert ids
    assert all(r["label"] != "good" for r in rate(ids).values())


def test_search_results_carry_a_deal_rating_and_the_tool_is_logged():
    db.ensure_db()
    r = agent.handle_message("test-" + uuid.uuid4().hex[:8], "1BR under $3,500")
    assert r.results and all(x.deal and x.deal["label"] for x in r.results)
    assert "tool:get_deal_rating" in [e.node for e in r.events]


def test_deal_tool_failure_falls_back_without_breaking_the_search(monkeypatch):
    db.ensure_db()
    schema, _, fallback = tools.TOOLS["get_deal_rating"]

    def boom(args):
        raise RuntimeError("down")
    monkeypatch.setitem(tools.TOOLS, "get_deal_rating", (schema, boom, fallback))
    r = agent.handle_message("test-" + uuid.uuid4().hex[:8], "1BR under $3,500")
    assert r.kind == "answer" and r.results and all(x.deal is None for x in r.results)
