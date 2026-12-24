"""Phase 3 verification: Replay Mode, GraphRAG /ask, live poller.

Needs redis, mongodb, falkordb (docker compose up -d); /ask also needs GEMINI_API_KEY or Ollama.
    uv run python -m tests.test_phase3_backend
    uv run pytest -s tests/test_phase3_backend.py
"""

import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from src.api.replay import replay_order
from src.collectors import fotmob
from src.db import mongo
from src.db import redis_client as rc
from src.graph import builder
from src.workers.poller import Poller
from tests.test_phase1_pipeline import API_URL, read_sse, start_api, wait_for_subscriber
from tests.test_phase2_commentary import llm_available

MATCH_ID = 5868175
SAMPLE = Path("samples/fotmob_sample.json")
QUESTION = "Who scored and assisted Barcelona's goals, and who was the highest-rated player?"


async def _close() -> None:
    await rc.close_redis()
    await mongo.close_mongo()


def ingest_sample() -> None:
    async def go() -> None:
        try:
            print("[ingest]", await builder.ingest(json.loads(SAMPLE.read_text(encoding="utf-8"))))
        finally:
            await _close()
    asyncio.run(go())


@pytest.fixture(scope="module")
def api():
    ingest_sample()
    proc = start_api()
    yield proc
    proc.terminate()
    proc.wait(timeout=10)


# ------------------------------------------------------------------ 1. replay

async def check_replay() -> None:
    try:
        expected = [e.event_id for e in replay_order(await mongo.get_timeline(MATCH_ID))]
        async with httpx.AsyncClient(base_url=API_URL, timeout=10) as http:
            received: list[dict] = []
            reader = asyncio.create_task(read_sse(http, MATCH_ID, len(expected), received))
            await wait_for_subscriber(MATCH_ID)
            t0 = time.monotonic()
            r = await http.post(f"/matches/{MATCH_ID}/replay", params={"speed_s": 0.1})
            assert r.status_code == 202, r.text
            assert (await http.post(f"/matches/{MATCH_ID}/replay")).status_code == 409  # one at a time
            mid_state = (await http.get(f"/matches/{MATCH_ID}/state")).json()
            await asyncio.wait_for(reader, timeout=60)
            took = time.monotonic() - t0
            assert [e["id"] for e in received] == expected, "replay order differs from Mongo timeline"
            await asyncio.sleep(0.3)
            status = (await http.get(f"/matches/{MATCH_ID}/replay")).json()
            final = (await http.get(f"/matches/{MATCH_ID}/state")).json()
            assert status["state"] == "finished" and status["published"] == len(expected), status
            assert final["status"] == "FT" and final["home"]["score"] == 3
            print(f"[replay] {len(received)} events streamed in Mongo order in {took:.1f}s "
                  f"(speed_s=0.1); mid-replay state={mid_state['status']} {mid_state['minute']}; "
                  f"final state={final['status']} {final['home']['score']}-{final['away']['score']}")
            print(f"         first={received[0]['id']}  last={received[-1]['id']}")

            r = await http.post(f"/matches/{MATCH_ID}/replay", params={"speed_s": 1.0})
            assert r.status_code == 202, r.text
            await asyncio.sleep(2)
            stopped = (await http.post(f"/matches/{MATCH_ID}/replay/stop")).json()
            restored = (await http.get(f"/matches/{MATCH_ID}/state")).json()
            assert stopped["state"] == "stopped" and 0 < stopped["published"] < len(expected), stopped
            assert restored["status"] == "FT", "stop must restore the final stored state"
            assert (await http.post(f"/matches/{MATCH_ID}/replay/stop")).status_code == 404
            print(f"[replay] stop: state={stopped['state']} after {stopped['published']}/{stopped['total']} "
                  f"events at {stopped['minute']}'; live_state restored to {restored['status']}")
    finally:
        await _close()


@pytest.mark.usefixtures("api")
def test_replay_streams_in_order_and_stops() -> None:
    asyncio.run(check_replay())


# ------------------------------------------------------------------ 2. GraphRAG /ask

def check_ask() -> dict:
    r = httpx.post(f"{API_URL}/ask", json={"question": QUESTION, "match_id": str(MATCH_ID)}, timeout=400)
    assert r.status_code == 200, r.text
    body = r.json()
    answer = body["answer"]
    for fact in ("Raphinha", "Rodri", "Cancelo", "9.4"):  # scorers, assisters, top rating
        assert fact in answer, f"{fact!r} missing from answer: {answer}"
    assert {"graph:goals", "graph:top_rated"} <= set(body["sources"]), body["sources"]
    assert body["cypher_used"] and "ShotEvent" in body["cypher_used"]
    print(f"\n[ask] Q: {QUESTION}\n      A: {answer}")
    print(f"      sources: {body['sources']}")
    print("      cypher_used:\n        " + body["cypher_used"].replace(";\n", ";\n        "))
    return body


@pytest.mark.usefixtures("api")
@pytest.mark.skipif(not llm_available(), reason="no LLM: set GEMINI_API_KEY or start Ollama")
def test_ask_is_graph_grounded() -> None:
    check_ask()


# ------------------------------------------------------------------ 3. poller

def check_poller_cli() -> None:
    cmd = [sys.executable, "-m", "src.workers.poller"]
    helped = subprocess.run([*cmd, "--help"], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert helped.returncode == 0 and "--match-id" in helped.stdout, helped.stderr
    dry = subprocess.run([*cmd, "--match-id", str(MATCH_ID), "--dry-run"],
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    log = dry.stdout + dry.stderr
    assert dry.returncode == 0, log
    assert "status=FT" in log and "reached FT" in log, log
    print("[poller] --help OK; dry poll:", next(l for l in log.splitlines() if "status=FT" in l).split(": ", 1)[1])


async def check_poller_diff() -> None:
    """Simulate a restart that missed 3 events: exactly those must be re-detected and published."""
    try:
        raw = json.loads(SAMPLE.read_text(encoding="utf-8"))
        ids = [e.event_id for e in fotmob.parse_match(raw).events]
        r = rc.get_redis()
        await r.sadd(f"match:{MATCH_ID}:seen_events", *ids)
        dropped = ids[-3:]
        await r.srem(f"match:{MATCH_ID}:seen_events", *dropped)
        sub = r.pubsub()
        await sub.subscribe(rc.events_channel(MATCH_ID))
        async with fotmob.new_client() as client:
            res = await Poller(MATCH_ID, interval_s=25).poll_once(client)
            again = await Poller(MATCH_ID, interval_s=25).poll_once(client)
        published = []
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            msg = await sub.get_message(ignore_subscribe_messages=True, timeout=0.3)
            if msg:
                published.append(json.loads(msg["data"])["data"]["event_id"])
        await sub.aclose()
        assert res.new_events == 3 and sorted(published) == sorted(dropped), (res, published)
        assert again.new_events == 0 and res.finished
        print(f"[poller] diff: {res.new_events} unseen events detected + published, second poll "
              f"{again.new_events}; finished={res.finished} ({res.status})")
    finally:
        await _close()


def test_poller_cli_and_diff() -> None:
    check_poller_cli()
    asyncio.run(check_poller_diff())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ingest_sample()
    proc = start_api()
    try:
        asyncio.run(check_replay())
        if llm_available():
            check_ask()
        else:
            print("[ask] SKIPPED: no LLM configured")
        check_poller_cli()
        asyncio.run(check_poller_diff())
    finally:
        proc.terminate()
        proc.wait(timeout=10)
    print("\nPHASE 3 VERIFICATION PASSED")
