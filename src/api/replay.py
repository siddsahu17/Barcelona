"""Replay Mode: re-broadcast a stored match timeline from MongoDB through Redis in (scaled) real time.

Each event is published as {kind, data} to match:{id}:events, so /matches/{id}/stream and the
commentary agent see a replay exactly like a live match. live_state is rebuilt progressively from
what the replayed events prove (score, shots, xG); possession/passes exist only as full-match totals,
so they stay empty until the final stored state is restored at the end.
"""

import asyncio
import logging
from dataclasses import dataclass, field, fields
from typing import Literal

from src.db import mongo
from src.db import redis_client as rc
from src.schemas.models import CommentaryEntry, LiveMatchState, ShotEvent, TeamLiveStats, minute_label

log = logging.getLogger("api.replay")

Event = ShotEvent | CommentaryEntry


def replay_order(events: list[Event]) -> list[Event]:
    """Timeline order; ticker summaries (stored at minute 0) move to half-time / full-time."""
    def key(e: Event) -> tuple[int, int]:
        if isinstance(e, CommentaryEntry):
            if e.event_type == "half_time_summary":
                return 45, 1_000
            if e.event_type == "post_match_summary":
                return 1_000_000, 0
        return e.minute, -1 if e.minute_added is None else e.minute_added
    return sorted(events, key=key)  # stable: keeps Mongo's order within a minute


def _clock(e: Event) -> int:
    return e.minute + (e.minute_added or 0)


@dataclass
class _Tally:
    score: int = 0
    shots: int = 0
    on_target: int = 0
    xg: float = 0.0

    def team(self, base: TeamLiveStats) -> TeamLiveStats:
        return TeamLiveStats(team_id=base.team_id, name=base.name, score=self.score, shots=self.shots,
                             shots_on_target=self.on_target, xg=round(self.xg, 2))


@dataclass
class ReplayStatus:
    match_id: int
    speed_s: float
    total: int
    state: Literal["running", "finished", "stopped", "failed"] = "running"
    published: int = 0
    minute: str | None = None
    error: str | None = None
    _task: asyncio.Task | None = field(default=None, repr=False)

    def public(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self) if not f.name.startswith("_")}


class ReplayManager:
    def __init__(self) -> None:
        self._replays: dict[int, ReplayStatus] = {}

    def status(self, match_id: int) -> ReplayStatus | None:
        return self._replays.get(match_id)

    async def start(self, match_id: int, speed_s: float, fresh: bool = True) -> ReplayStatus:
        current = self._replays.get(match_id)
        if current and current.state == "running":
            raise RuntimeError(f"replay already running for match {match_id}")
        events = replay_order(await mongo.get_timeline(match_id))
        final = await mongo.get_live_state(match_id)
        if not events or final is None:
            raise LookupError(f"match {match_id} has no stored timeline in MongoDB")
        if fresh:
            await rc.reset_replay_keys(match_id)
        status = ReplayStatus(match_id=match_id, speed_s=speed_s, total=len(events))
        status._task = asyncio.create_task(self._run(status, events, final), name=f"replay-{match_id}")
        self._replays[match_id] = status
        return status

    async def stop(self, match_id: int) -> ReplayStatus | None:
        status = self._replays.get(match_id)
        if status is None or status.state != "running" or status._task is None:
            return None
        status._task.cancel()
        await asyncio.gather(status._task, return_exceptions=True)
        return status

    async def shutdown(self) -> None:
        for match_id in list(self._replays):
            await self.stop(match_id)

    async def _run(self, status: ReplayStatus, events: list[Event], final: LiveMatchState) -> None:
        sides = {final.home.team_id: _Tally(), final.away.team_id: _Tally()}
        other = {final.home.team_id: final.away.team_id, final.away.team_id: final.home.team_id}
        prev_clock = 0
        log.info("replay start match=%s events=%d speed_s=%s", status.match_id, status.total, status.speed_s)
        try:
            for e in events:
                clock = _clock(e)
                if clock > prev_clock:
                    await asyncio.sleep((clock - prev_clock) * status.speed_s)
                    prev_clock = clock
                if isinstance(e, ShotEvent) and e.team_id in sides:
                    t = sides[e.team_id]
                    t.shots += 1
                    t.xg += e.expected_goals or 0
                    t.on_target += e.is_on_target
                    if e.result == "Goal":
                        sides[other[e.team_id] if e.is_own_goal else e.team_id].score += 1
                status.minute = minute_label(e.minute, e.minute_added) if e.minute else status.minute
                await rc.set_live_state(status.match_id, final.model_copy(update={
                    "status": "REPLAY", "finished": False, "minute": status.minute,
                    "home": sides[final.home.team_id].team(final.home),
                    "away": sides[final.away.team_id].team(final.away)}))
                await rc.publish_event(status.match_id, e)
                status.published += 1
            await rc.set_live_state(status.match_id, final)
            status.state = "finished"
            log.info("replay finished match=%s published=%d", status.match_id, status.published)
        except asyncio.CancelledError:
            status.state = "stopped"
            await rc.set_live_state(status.match_id, final)  # don't leave a half-replayed state behind
            log.info("replay stopped match=%s published=%d/%d", status.match_id, status.published, status.total)
            raise
        except Exception as exc:
            status.state, status.error = "failed", f"{type(exc).__name__}: {exc}"
            log.error("replay failed match=%s: %s", status.match_id, status.error)
