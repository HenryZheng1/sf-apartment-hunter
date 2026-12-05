"""FastAPI routes. Run with: uvicorn backend.app:app --port 8000"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

load_dotenv()

from . import agent, db, llm, memory  # noqa: E402
from .models import ChatResponse, Filters  # noqa: E402

state = {"data": False}


@asynccontextmanager
async def lifespan(_: FastAPI):
    state["data"] = db.ensure_db()
    yield


app = FastAPI(title="SF Apartment Hunter", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",")],
                   allow_methods=["*"], allow_headers=["*"])

SESSION = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class ChatRequest(BaseModel):
    session_id: str = SESSION
    message: str = Field(max_length=5000)  # the input guard enforces the real 1,000 character limit with a friendly reply


class SearchRequest(BaseModel):
    session_id: str = SESSION
    filters: Filters


class DraftRequest(BaseModel):
    session_id: str = SESSION
    listing_id: str = Field(pattern=r"^[LD]\d{3,6}$")


def _no_data() -> ChatResponse:
    return ChatResponse(reply="No listing data is loaded yet. Build the database first (see the README).", filters=Filters(), kind="error")


# Plain `def` endpoints run in a thread pool, so the UI can poll events while a turn is running.
@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    return agent.handle_message(req.session_id, req.message) if state["data"] else _no_data()


@app.post("/api/search", response_model=ChatResponse)
def search(req: SearchRequest):
    return agent.handle_search(req.session_id, req.filters) if state["data"] else _no_data()


@app.post("/api/draft")
def draft(req: DraftRequest):
    if not state["data"]:
        return {"refused": True, "reason": "No listing data is loaded yet.", "events": []}
    return agent.handle_draft(req.session_id, req.listing_id)


@app.get("/api/session/{session_id}")
def session(session_id: str, events_after: int = 0, events_only: bool = False):
    """Profile, messages, last results and events. `events_only` is the light poll used for the live step line."""
    if not state["data"]:
        return {"profile": {}, "messages": [], "results": [], "flagged": [], "events": []}
    events = db.get_events(session_id, after=events_after)
    if events_only:
        return {"events": events}
    results, flagged = db.load_results(session_id)
    return {"profile": memory.load_profile(session_id).model_dump(), "messages": db.all_messages(session_id),
            "results": results, "flagged": flagged, "events": events}


@app.get("/api/health")
def health():
    info = {"status": "ok" if state["data"] else "no_data", "llm": llm.describe(), "db": db.db_path().name,
            "travel_times": "google" if os.environ.get("GOOGLE_MAPS_API_KEY") else "estimate"}
    if state["data"]:
        with db.connect() as c:
            info["listings"] = c.execute("SELECT COUNT(*) FROM listings").fetchone()[0]
    return info
