"""Live FotMob polling worker: fetch -> diff vs Redis seen_events -> MongoDB + FalkorDB -> Redis state + Pub/Sub.

    uv run python -m src.workers.poller --match-id 5868175 [--interval 25] [--once] [--dry-run]

Per poll: events not yet in match:{id}:seen_events are upserted to MongoDB, the graph is MERGEd, and
then each event is SADDed and published (storage is at-least-once; publish happens once per event).
live_state/shots/players are rewritten only when the state actually changed. Stops on FT/finished,
SIGINT or SIGTERM.
"""

import argparse
import asyncio
import hashlib
import logging
import signal
import sys
from dataclasses import dataclass

import httpx

from src.collectors import fotmob
from src.config import get_settings
from src.db import mongo
from src.db import redis_client as rc
from src.graph import builder

log = logging.getLogger("workers.poller")

FINAL_STATUSES = {"FT", "AET", "Pen", "AP"}


@dataclass(frozen=True)
class PollResult:
    status: str
    minute: str | None
    finished: bool
    new_events: int
    state_changed: bool
    dry_run: bool


class Poller:
    def __init__(self, match_id: int, interval_s: float, dry_run: bool = False) -> None:
        self.match_id = match_id
        self.interval_s = interval_s
        self.dry_run = dry_run
        self._state_hash: str | None = None
        self.stop_event = asyncio.Event()

    async def poll_once(self, client: httpx.AsyncClient) -> PollResult:
        raw = await fotmob.fetch_match(client, self.match_id)
        pm = fotmob.parse_match(raw)
        unseen = await rc.unseen_event_ids(self.match_id, [e.event_id for e in pm.events])
        new = sorted((e for e in pm.events if e.event_id in unseen),
                     key=lambda e: (e.minute, e.minute_added or 0))
        state_hash = hashlib.sha256(pm.state.model_dump_json().encode()).hexdigest()
        changed = state_hash != self._state_hash
        finished = pm.state.finished or pm.state.status in FINAL_STATUSES

        if not self.dry_run and (new or changed):
            await builder.persist(pm, raw, events=new)
            if changed:
                await rc.set_live_state(self.match_id, pm.state)
                await rc.set_shots(self.match_id, pm.shots)
                await rc.set_players(self.match_id, pm.players)
            for e in new:
                if await rc.is_new_event(self.match_id, e.event_id):
                    await rc.publish_event(self.match_id, e)
        if not self.dry_run:
            self._state_hash = state_hash
        return PollResult(status=pm.state.status, minute=pm.state.minute, finished=finished,
                          new_events=len(new), state_changed=changed, dry_run=self.dry_run)

    def install_signal_handlers(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self.stop_event.set)
            except NotImplementedError:  # Windows event loops: fall back to signal.signal
                signal.signal(sig, lambda *_: loop.call_soon_threadsafe(self.stop_event.set))

    async def run(self, once: bool = False) -> PollResult | None:
        self.install_signal_handlers()
        last: PollResult | None = None
        log.info("poller start match=%s interval=%ss dry_run=%s", self.match_id, self.interval_s, self.dry_run)
        async with fotmob.new_client() as client:
            while not self.stop_event.is_set():
                try:
                    last = await self.poll_once(client)
                    log.info("poll match=%s status=%s minute=%s new_events=%d state_changed=%s%s",
                             self.match_id, last.status, last.minute, last.new_events, last.state_changed,
                             " (dry run: nothing written)" if self.dry_run else "")
                except (httpx.HTTPError, fotmob.FotMobError, KeyError, ValueError) as exc:
                    log.error("poll match=%s failed: %s: %s (retrying next tick)",
                              self.match_id, type(exc).__name__, exc)
                if last and last.finished:
                    log.info("match=%s reached %s — stopping", self.match_id, last.status)
                    break
                if once:
                    break
                try:
                    await asyncio.wait_for(self.stop_event.wait(), timeout=self.interval_s)
                except TimeoutError:
                    pass
        if self.stop_event.is_set():
            log.info("poller match=%s stopped by signal", self.match_id)
        return last


async def _main(args: argparse.Namespace) -> int:
    try:
        result = await Poller(args.match_id, args.interval, args.dry_run).run(once=args.once)
    finally:
        await rc.close_redis()
        await mongo.close_mongo()
    return 0 if result is not None else 1


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    p = argparse.ArgumentParser(description="Poll one FotMob match and fan it out to Redis, MongoDB and FalkorDB")
    p.add_argument("--match-id", type=int, required=True)
    p.add_argument("--interval", type=float, default=get_settings().fotmob_poll_interval_seconds,
                   help="seconds between polls (default: FOTMOB_POLL_INTERVAL_SECONDS)")
    p.add_argument("--once", action="store_true", help="poll a single time and exit")
    p.add_argument("--dry-run", action="store_true", help="fetch + diff only; write nothing")
    sys.exit(asyncio.run(_main(p.parse_args())))


if __name__ == "__main__":
    main()
