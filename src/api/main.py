"""FastAPI read layer + replay control + GraphRAG copilot. No scraping or polling runs here."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.sse import EventSourceResponse, ServerSentEvent
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from redis.exceptions import RedisError

from src.api.replay import ReplayManager, replay_order
from src.config import get_settings
from src.db import mongo
from src.db import redis_client as rc
from src.graph.builder import get_graph
from src.graph.rag import GraphRAG
from src.graph.tactical import tactical_graph
from src.schemas.models import CommentaryEntry, LiveMatchState, MatchInfo, PlayerMatchStats, ShotEvent

log = logging.getLogger("api")

replays = ReplayManager()
_rag: GraphRAG | None = None
AUDIO_DIR = get_settings().audio_dir
AUDIO_DIR.mkdir(parents=True, exist_ok=True)


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    await replays.shutdown()
    await rc.close_redis()
    await mongo.close_mongo()


app = FastAPI(title="CulerNation — El Cerebro Live", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)
app.mount("/audio-files", StaticFiles(directory=AUDIO_DIR), name="audio-files")


def _not_found(match_id: int, what: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"no {what} cached for match {match_id}")


@app.get("/health")
async def health() -> dict:
    """Redis is required (503 if down); MongoDB and FalkorDB are reported individually."""
    async def check(name: str, probe) -> tuple[str, str]:
        try:
            await asyncio.wait_for(probe(), timeout=3)
            return name, "ok"
        except Exception as exc:  # report, don't raise: the UI shows per-store status
            log.error("health %s failed: %s: %s", name, type(exc).__name__, exc)
            return name, f"error: {type(exc).__name__}"

    results = dict(await asyncio.gather(
        check("redis", rc.get_redis().ping),
        check("mongo", mongo.ping),
        check("falkordb", lambda: asyncio.to_thread(get_graph().ro_query, "RETURN 1")),
    ))
    if results["redis"] != "ok":
        raise HTTPException(status_code=503, detail=results)
    return {"status": "ok" if all(v == "ok" for v in results.values()) else "degraded", **results}


@app.get("/matches", response_model=list[MatchInfo])
async def list_matches() -> list[MatchInfo]:
    """Stored matches (MongoDB), newest first — feeds the match picker."""
    return await mongo.list_matches()


# ---------------------------------------------------------------- live state (Redis)

@app.get("/matches/{match_id}/state", response_model=LiveMatchState)
async def match_state(match_id: int) -> LiveMatchState:
    state = await rc.get_live_state(match_id) or await mongo.get_live_state(match_id)
    if state is None:
        raise _not_found(match_id, "live state")
    return state


@app.get("/matches/{match_id}/shots", response_model=list[ShotEvent])
async def match_shots(match_id: int) -> list[ShotEvent]:
    shots = await rc.get_shots(match_id)
    if shots is None:
        shots = await mongo.get_shots(match_id) or None
    if shots is None:
        raise _not_found(match_id, "shots")
    return sorted(shots, key=lambda s: (s.minute, s.minute_added or 0, s.shot_id))


@app.get("/matches/{match_id}/players", response_model=list[PlayerMatchStats])
async def match_players(match_id: int) -> list[PlayerMatchStats]:
    players = await rc.get_players(match_id) or await mongo.get_players(match_id)
    if players is None:
        raise _not_found(match_id, "players")
    return players


@app.get("/matches/{match_id}/timeline", response_model=list[CommentaryEntry])
async def match_timeline(match_id: int) -> list[CommentaryEntry]:
    """Stored ticker commentary in replay order (MongoDB) — hydrates the commentary feed."""
    events = [e for e in replay_order(await mongo.get_timeline(match_id)) if isinstance(e, CommentaryEntry)]
    if not events:
        raise _not_found(match_id, "timeline")
    return events


@app.get("/matches/{match_id}/graph")
async def match_graph(match_id: int, team_id: int | None = None) -> dict:
    """Tactical graph (FalkorDB, read-only): player nodes + PASSES_TO / ASSISTED edges."""
    try:
        return await asyncio.to_thread(tactical_graph, match_id, team_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/matches/{match_id}/stream", response_class=EventSourceResponse)
async def match_stream(match_id: int) -> AsyncIterator[ServerSentEvent]:
    """SSE relay of match:{id}:events. SSE `event` = model kind, `id` = idempotent event_id."""
    async for message in rc.subscribe_events(match_id):
        envelope = json.loads(message)
        yield ServerSentEvent(raw_data=json.dumps(envelope["data"]), event=envelope["kind"],
                              id=envelope["data"].get("event_id"))


@app.get("/matches/{match_id}/audio/stream", response_class=EventSourceResponse)
async def audio_stream(match_id: int) -> AsyncIterator[ServerSentEvent]:
    """SSE relay of match:{id}:audio (Drury lines). Adds `audio_url` when the clip is served here."""
    async for message in rc.subscribe_audio(match_id):
        line = json.loads(message)
        clip = Path(line["audio_path"])
        if clip.resolve().parent == AUDIO_DIR.resolve():
            line["audio_url"] = f"/audio-files/{clip.name}"
        yield ServerSentEvent(raw_data=json.dumps(line), event="DruryLine", id=line["event_id"])


# ---------------------------------------------------------------- replay (MongoDB -> Redis)

@app.post("/matches/{match_id}/replay", status_code=202)
async def start_replay(match_id: int, speed_s: float = Query(2.0, gt=0, le=60),
                       fresh: bool = Query(True, description="clear live_state + goal-line claims first")) -> dict:
    """Re-broadcast the stored timeline at `speed_s` seconds per match minute."""
    try:
        return (await replays.start(match_id, speed_s, fresh)).public()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/matches/{match_id}/replay/stop")
async def stop_replay(match_id: int) -> dict:
    status = await replays.stop(match_id)
    if status is None:
        raise HTTPException(status_code=404, detail=f"no running replay for match {match_id}")
    return status.public()


@app.get("/matches/{match_id}/replay")
async def replay_status(match_id: int) -> dict:
    status = replays.status(match_id)
    if status is None:
        raise HTTPException(status_code=404, detail=f"no replay started for match {match_id}")
    return status.public()


# ---------------------------------------------------------------- GraphRAG copilot

class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    match_id: str | None = None


class AskResponse(BaseModel):
    answer: str
    cypher_used: str | None
    sources: list[str]


@app.post("/ask", response_model=AskResponse)
async def ask(req: AskRequest) -> AskResponse:
    global _rag
    if req.match_id is not None and not req.match_id.isdigit():
        raise HTTPException(status_code=422, detail="match_id must be numeric")
    _rag = _rag or GraphRAG()
    try:
        return AskResponse(**await _rag.ask(req.question, int(req.match_id) if req.match_id else None))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (ValueError, RuntimeError) as exc:  # ungrounded answer / every LLM backend failed
        log.error("ask failed: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
