"""MongoDB cold storage: `matches` (metadata + state + raw snapshot) and `match_events` (Replay Mode).

Every write is an upsert keyed on our deterministic ids (_id = match_id / event_id), so re-running
an ingest never duplicates documents.
"""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime

from pymongo import ASCENDING, AsyncMongoClient, UpdateOne
from pymongo.asynchronous.database import AsyncDatabase

from src.config import get_settings
from src.schemas.models import CommentaryEntry, LiveMatchState, MatchInfo, PlayerMatchStats, ShotEvent

log = logging.getLogger("db.mongo")

_client: AsyncMongoClient | None = None


def get_db() -> AsyncDatabase:
    global _client
    s = get_settings()
    if _client is None:
        _client = AsyncMongoClient(s.mongo_uri, tz_aware=True)
    return _client[s.mongo_db_name]


async def close_mongo() -> None:
    global _client
    if _client is not None:
        await _client.close()
        _client = None


async def ensure_indexes() -> None:
    await get_db().match_events.create_index(
        [("match_id", ASCENDING), ("minute", ASCENDING)], name="match_minute")


async def upsert_match(info: MatchInfo, state: LiveMatchState, players: Sequence[PlayerMatchStats],
                       raw_snapshot: dict | None = None) -> None:
    doc = {
        "info": info.model_dump(mode="json"),
        "live_state": state.model_dump(mode="json"),
        "players": [p.model_dump(mode="json") for p in players],
        "updated_at": datetime.now(UTC),
    }
    if raw_snapshot is not None:
        doc["raw_snapshot"] = raw_snapshot
    await get_db().matches.update_one({"_id": info.match_id}, {"$set": doc}, upsert=True)


async def upsert_events(events: Sequence[ShotEvent | CommentaryEntry]) -> tuple[int, int]:
    """Upsert events by event_id. Returns (inserted, matched_existing)."""
    if not events:
        return 0, 0
    ops = [UpdateOne({"_id": e.event_id},
                     {"$set": {"kind": type(e).__name__, **e.model_dump(mode="json")}}, upsert=True)
           for e in events]
    res = await get_db().match_events.bulk_write(ops, ordered=False)
    return res.upserted_count, res.matched_count


async def get_match_info(match_id: int) -> MatchInfo | None:
    doc = await get_db().matches.find_one({"_id": match_id}, {"info": 1})
    return MatchInfo.model_validate(doc["info"]) if doc else None


async def goal_shots_until(match_id: int, minute: int, minute_added: int | None) -> list[ShotEvent]:
    """Goals with (minute, added) <= the given mark, in order — the scoreline at that moment."""
    cursor = get_db().match_events.find(
        {"match_id": match_id, "kind": "ShotEvent", "result": "Goal", "minute": {"$lte": minute}},
        {"_id": 0, "kind": 0},
    ).sort([("minute", ASCENDING), ("minute_added", ASCENDING)])
    mark = (minute, minute_added or 0)
    shots = [ShotEvent.model_validate(d) async for d in cursor]
    return [s for s in shots if (s.minute, s.minute_added or 0) <= mark]


def _event_model(doc: dict) -> ShotEvent | CommentaryEntry:
    kind = doc.pop("kind")
    doc.pop("_id", None)
    return ShotEvent.model_validate(doc) if kind == "ShotEvent" else CommentaryEntry.model_validate(doc)


async def get_timeline(match_id: int) -> list[ShotEvent | CommentaryEntry]:
    """All stored events for a match in (minute, minute_added) order — served by the match_minute index."""
    cursor = get_db().match_events.find({"match_id": match_id}).sort(
        [("minute", ASCENDING), ("minute_added", ASCENDING), ("kind", ASCENDING), ("_id", ASCENDING)])
    return [_event_model(d) async for d in cursor]


async def get_commentary(match_id: int | None = None) -> list[CommentaryEntry]:
    query: dict = {"kind": "CommentaryEntry"}
    if match_id is not None:
        query["match_id"] = match_id
    return [_event_model(d) async for d in get_db().match_events.find(query)]  # type: ignore[misc]


async def get_live_state(match_id: int) -> LiveMatchState | None:
    doc = await get_db().matches.find_one({"_id": match_id}, {"live_state": 1})
    return LiveMatchState.model_validate(doc["live_state"]) if doc else None


async def get_players(match_id: int) -> list[PlayerMatchStats] | None:
    doc = await get_db().matches.find_one({"_id": match_id}, {"players": 1})
    return [PlayerMatchStats.model_validate(p) for p in doc["players"]] if doc else None


async def get_shots(match_id: int) -> list[ShotEvent]:
    cursor = get_db().match_events.find({"match_id": match_id, "kind": "ShotEvent"}, {"kind": 0, "_id": 0})
    return [ShotEvent.model_validate(d) async for d in cursor]


async def list_matches() -> list[MatchInfo]:
    cursor = get_db().matches.find({}, {"info": 1}).sort("info.kickoff_utc", -1)
    return [MatchInfo.model_validate(d["info"]) async for d in cursor]


async def ping() -> None:
    await get_db().command("ping")
