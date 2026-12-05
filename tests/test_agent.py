"""End-to-end turns on the fixture database with the rule-based LLM fallback."""
import uuid

from backend import agent, db, tools


def sid():
    db.ensure_db()
    return "test-" + uuid.uuid4().hex[:8]


def test_search_turn_returns_ranked_results_and_one_reply():
    r = agent.handle_message(sid(), "studio or 1BR under $2,600 within 20 min of Caltrain, bright and quiet")
    assert r.kind == "answer" and r.reply and 0 < len(r.results) <= 10
    totals = [x.score.total for x in r.results]
    assert totals == sorted(totals, reverse=True)
    assert [e.node for e in r.events][:3] == ["input_guard", "load_memory", "route"] and r.events[-1].node == "respond"


def test_profile_persists_and_refines():
    s = sid()
    agent.handle_message(s, "studio under $2k in the Mission")
    r = agent.handle_message(s, "actually $3.5k is fine")
    assert r.filters.max_price == 3500 and r.filters.beds == [0] and r.filters.neighborhoods == ["Mission"]


def test_zero_results_suggests_a_relaxation():
    r = agent.handle_message(sid(), "studio or 1BR under $2k within 5 min of Caltrain")
    assert r.results == [] and "helps most" in r.reply


def test_high_risk_listing_gets_no_draft():
    s = sid()
    agent.handle_message(s, "2 bedroom under $3,500")
    d = agent.handle_draft(s, "L063")
    assert d["refused"] and "scam" in d["reason"]


def test_tool_cap_returns_partial_results(monkeypatch):
    monkeypatch.setattr(tools, "MAX_TOOL_CALLS", 1)
    r = agent.handle_message(sid(), "1br under $3,000 within 25 min of Caltrain")
    assert r.kind == "answer" and "partial" in r.reply


def test_exceptions_become_a_friendly_error(monkeypatch):
    monkeypatch.setattr(agent, "route_message", lambda *a, **k: 1 / 0)
    r = agent.handle_message(sid(), "1br under $3,000")
    assert r.kind == "error" and "went wrong" in r.reply


def test_unlisted_tool_is_blocked():
    assert "error" in tools.call_tool(tools.Turn(sid()), "run_sql", {"query": "DROP TABLE listings"})
