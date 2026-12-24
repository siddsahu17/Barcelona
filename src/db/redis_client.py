"""Async Redis helpers: live-state cache, per-match snapshots, SADD dedup, Pub/Sub."""

import json
import logging
from collections.abc import AsyncIterator, Sequence
from typing import TypeVar

import redis.asyncio as redis
from pydantic import BaseModel, TypeAdapter

from src.config import get_settings
from src.schemas.models import DruryLine, LiveMatchState, PlayerMatchStats, ShotEvent

log = logging.getLogger("db.redis")

M = TypeVar("M", bound=BaseModel)
_pool: redis.Redis | None = None


def get_redis() -> redis.Redis:
    global _pool
    if _pool is None:
        _pool = redis.from_url(get_settings().redis_url, decode_responses=True)
    return _pool


async def close_redis() -> None:
    global _pool
    if _pool is not None:
        await _pool.aclose()
        _pool = None


def _key(match_id: int, name: str) -> str:
    return f"match:{match_id}:{name}"


def events_channel(match_id: int) -> str:
    return _key(match_id, "events")


def audio_channel(match_id: int) -> str:
    return _key(match_id, "audio")


# ---------------------------------------------------------------- live state

async def set_live_state(match_id: int, state: LiveMatchState) -> None:
    await get_redis().set(_key(match_id, "live_state"), state.model_dump_json())


async def get_live_state(match_id: int) -> LiveMatchState | None:
    raw = await get_redis().get(_key(match_id, "live_state"))
    return LiveMatchState.model_validate_json(raw) if raw else None


# ---------------------------------------------------------------- snapshots (shots / players)

async def _set_list(match_id: int, name: str, items: Sequence[BaseModel]) -> None:
    await get_redis().set(_key(match_id, name), json.dumps([i.model_dump(mode="json") for i in items]))


async def _get_list(match_id: int, name: str, model: type[M]) -> list[M] | None:
    raw = await get_redis().get(_key(match_id, name))
    return TypeAdapter(list[model]).validate_json(raw) if raw else None


async def set_shots(match_id: int, shots: Sequence[ShotEvent]) -> None:
    await _set_list(match_id, "shots", shots)


async def get_shots(match_id: int) -> list[ShotEvent] | None:
    return await _get_list(match_id, "shots", ShotEvent)


async def set_players(match_id: int, players: Sequence[PlayerMatchStats]) -> None:
    await _set_list(match_id, "players", players)


async def get_players(match_id: int) -> list[PlayerMatchStats] | None:
    return await _get_list(match_id, "players", PlayerMatchStats)


# ---------------------------------------------------------------- dedup + pub/sub

async def is_new_event(match_id: int, event_id: str) -> bool:
    """SADD returns 1 only the first time a member is added: O(1), restart-safe dedup."""
    return await get_redis().sadd(_key(match_id, "seen_events"), event_id) == 1


async def claim_goal_line(match_id: int, minute: str) -> bool:
    """SADD match:{id}:goal_lines: True for the first source (shot or ticker) to claim this goal minute."""
    return await get_redis().sadd(_key(match_id, "goal_lines"), minute) == 1


async def release_goal_line(match_id: int, minute: str) -> None:
    """Undo a claim when generation fails, so a later source of the same goal can retry."""
    await get_redis().srem(_key(match_id, "goal_lines"), minute)


async def publish_event(match_id: int, payload: BaseModel) -> int:
    """Publish {"kind": <model name>, "data": <model>} as JSON; returns subscriber count."""
    envelope = {"kind": type(payload).__name__, "data": payload.model_dump(mode="json")}
    return await get_redis().publish(events_channel(match_id), json.dumps(envelope))


async def publish_audio(match_id: int, line: DruryLine) -> int:
    """Publish a generated commentary line (flat JSON) to match:{id}:audio."""
    return await get_redis().publish(audio_channel(match_id), line.model_dump_json())


async def subscribe(channel: str) -> AsyncIterator[str]:
    """Yield raw messages from one Pub/Sub channel until the consumer stops iterating."""
    pubsub = get_redis().pubsub()
    await pubsub.subscribe(channel)
    try:
        async for msg in pubsub.listen():
            if msg["type"] == "message":
                yield msg["data"]
    finally:
        await pubsub.unsubscribe(channel)
        await pubsub.aclose()


def subscribe_events(match_id: int) -> AsyncIterator[str]:
    return subscribe(events_channel(match_id))


def subscribe_audio(match_id: int) -> AsyncIterator[str]:
    return subscribe(audio_channel(match_id))


async def unseen_event_ids(match_id: int, event_ids: Sequence[str]) -> set[str]:
    """Read-only diff against match:{id}:seen_events (SMISMEMBER); nothing is marked seen."""
    if not event_ids:
        return set()
    flags = await get_redis().smismember(_key(match_id, "seen_events"), list(event_ids))
    return {eid for eid, seen in zip(event_ids, flags) if not seen}


async def reset_replay_keys(match_id: int) -> None:
    """Fresh replay: drop the cached live state and goal-line claims (seen_events belongs to the poller)."""
    await get_redis().delete(_key(match_id, "live_state"), _key(match_id, "goal_lines"))
