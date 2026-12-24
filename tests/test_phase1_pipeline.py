"""Phase 1 end-to-end verification: FotMob -> models -> Redis (dedup + Pub/Sub) -> FastAPI (REST + SSE).

Needs Redis running (docker compose up -d redis). Run either way:
    uv run python -m tests.test_phase1_pipeline [--match-id 5868175]
    uv run pytest -s
"""

import argparse
import asyncio
import json
import logging
import subprocess
import sys
import time

import httpx

from src.collectors import fotmob, soccerdata_loader
from src.db import redis_client as rc

log = logging.getLogger("phase1")

DEFAULT_MATCH_ID = 5868175  # Barcelona 3-0 Real Sociedad, 2026-12-19
API_PORT = 8765
API_URL = f"http://127.0.0.1:{API_PORT}"


def start_api() -> subprocess.Popen:
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "src.api.main:app",
                             "--port", str(API_PORT), "--log-level", "warning"])
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"API process exited early with code {proc.returncode}")
        try:
            if httpx.get(f"{API_URL}/health", timeout=1).status_code == 200:
                return proc
        except httpx.TransportError:
            pass
        time.sleep(0.3)
    proc.terminate()
    raise RuntimeError("API did not become healthy within 20s")


async def read_sse(client: httpx.AsyncClient, match_id: int, expected: int, out: list[dict]) -> None:
    """Collect SSE events (event/id/data) from /stream until `expected` arrive."""
    async with client.stream("GET", f"{API_URL}/matches/{match_id}/stream", timeout=None) as resp:
        resp.raise_for_status()
        event: dict = {}
        async for line in resp.aiter_lines():
            if not line:
                if "data" in event:
                    out.append(event)
                    if len(out) >= expected:
                        return
                event = {}
            elif not line.startswith(":"):  # ':' lines are keepalive comments
                field, _, value = line.partition(":")
                event[field] = value.removeprefix(" ")


async def wait_for_subscriber(match_id: int, timeout: float = 10) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        counts = await rc.get_redis().pubsub_numsub(rc.events_channel(match_id))
        if counts and counts[0][1] >= 1:
            return
        await asyncio.sleep(0.1)
    raise TimeoutError("SSE endpoint never subscribed to the Redis channel")


async def push_events(match_id: int, events: list) -> int:
    """One poller pass: dedupe via SADD, publish only unseen events. Returns how many were new."""
    new = 0
    for ev in events:
        if await rc.is_new_event(match_id, ev.event_id):
            await rc.publish_event(match_id, ev)
            new += 1
    return new


async def run(match_id: int) -> None:
    # 1. Real fetch + parse
    async with fotmob.new_client() as client:
        raw = await fotmob.fetch_match(client, match_id)
    shots, players = fotmob.parse_shots(raw), fotmob.parse_players(raw)
    commentary = fotmob.parse_commentary(raw)
    state = fotmob.parse_live_state(raw, shots, commentary)
    events = sorted([*shots, *commentary], key=lambda e: (e.minute, e.minute_added or 0))
    assert len({e.event_id for e in events}) == len(events), "event_id collision"
    print(f"[fetch] {raw['general']['matchName']}: shots={len(shots)} commentary={len(commentary)} "
          f"players={len(players)}")

    # 2. Clean slate for this match so pass counts are deterministic
    r = rc.get_redis()
    await r.delete(*(f"match:{match_id}:{k}" for k in ("live_state", "shots", "players", "seen_events")))

    api = start_api()
    try:
        async with httpx.AsyncClient(timeout=10) as http:
            # 3. Pass 1: open SSE, write snapshots, publish all events
            received: list[dict] = []
            reader = asyncio.create_task(read_sse(http, match_id, len(events), received))
            await wait_for_subscriber(match_id)
            await rc.set_live_state(match_id, state)
            await rc.set_shots(match_id, shots)
            await rc.set_players(match_id, players)
            new_first = await push_events(match_id, events)
            await asyncio.wait_for(reader, timeout=15)
            assert new_first == len(events), f"pass 1 expected {len(events)} new, got {new_first}"
            assert [e["id"] for e in received] == [e.event_id for e in events], "SSE order/ids mismatch"
            print(f"[redis] pass 1: {new_first} new events published; SSE received {len(received)}")

            # 4. Pass 2 (simulated worker restart): SADD must reject every event
            new_second = await push_events(match_id, events)
            assert new_second == 0, f"dedup failed: {new_second} events re-published"
            seen = await r.scard(f"match:{match_id}:seen_events")
            print(f"[redis] pass 2: {new_second} new events (seen_events set size={seen}) — dedup OK")

            # 5. REST round-trips
            health = (await http.get(f"{API_URL}/health")).json()
            api_state = (await http.get(f"{API_URL}/matches/{match_id}/state")).json()
            api_shots = (await http.get(f"{API_URL}/matches/{match_id}/shots")).json()
            api_players = (await http.get(f"{API_URL}/matches/{match_id}/players")).json()
            missing = (await http.get(f"{API_URL}/matches/1/state")).status_code
    finally:
        api.terminate()
        api.wait(timeout=10)
        await rc.close_redis()

    assert health["status"] == "ok" and health["redis"] == "ok", health
    assert api_state == state.model_dump(mode="json")
    assert len(api_shots) == len(shots) and len(api_players) == len(players)
    assert missing == 404

    print_summary(api_state, api_shots, api_players, received)
    check_soccerdata()


def print_summary(state: dict, shots: list[dict], players: list[dict], sse: list[dict]) -> None:
    h, a = state["home"], state["away"]
    print(f"\n[api] /health OK | /state: {h['name']} {h['score']}-{a['score']} {a['name']} "
          f"({state['status']}, {state['minute']})")
    for label, k in [("possession %", "possession"), ("xG", "xg"), ("shots", "shots"),
                     ("on target", "shots_on_target"), ("passes", "passes"), ("pass acc %", "pass_accuracy")]:
        print(f"      {label:<13} {h[k]!s:>6}  {a[k]!s:>6}")
    goals = [s for s in shots if s["result"] == "Goal"]
    print(f"[api] /shots: {len(shots)} shots, {len(goals)} goals, "
          f"total xG={sum(s['expected_goals'] or 0 for s in shots):.2f}")
    for s in goals:
        print(f"      {s['minute']}' {s['player_name']:<20} xG={s['expected_goals']:.2f} "
              f"at ({s['x']:.1f}, {s['y']:.1f})m {s['situation']}")
    rated = sorted((p for p in players if p["rating"] is not None), key=lambda p: -p["rating"])
    print(f"[api] /players: {len(players)} players ({len(players) - len(rated)} unrated subs). Top 3:")
    for p in rated[:3]:
        print(f"      #{p['shirt_number']:<3} {p['name']:<20} {p['team_name']:<14} {p['rating']}")
    kinds = {e["event"] for e in sse}
    print(f"[api] /stream: {len(sse)} SSE events, kinds={sorted(kinds)}, first id={sse[0]['id']}")


def check_soccerdata() -> None:
    print("\n[soccerdata]")
    results = soccerdata_loader.run_checks()
    for name, res in results.items():
        if isinstance(res, Exception):
            print(f"      {name}: UNAVAILABLE — {type(res).__name__}: {str(res)[:120]}")
        else:
            print(f"      {name}: {len(res)} rows, columns={list(res.columns)}")
    espn = results["espn_schedule"]
    assert not isinstance(espn, Exception) and not espn.empty, "ESPN schedule must load"


def test_phase1_pipeline() -> None:
    asyncio.run(run(DEFAULT_MATCH_ID))


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--match-id", type=int, default=DEFAULT_MATCH_ID)
    asyncio.run(run(p.parse_args().match_id))
    print("\nPHASE 1 VERIFICATION PASSED")
