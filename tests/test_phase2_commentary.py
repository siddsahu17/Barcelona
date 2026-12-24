"""Phase 2 end-to-end: sample -> Mongo/FalkorDB ingest -> Redis events -> commentary agent -> mp3 + match:{id}:audio.

Needs redis, mongodb, falkordb (docker compose up -d) and an LLM (GEMINI_API_KEY or a running Ollama).
    uv run python -m tests.test_phase2_commentary
    uv run pytest -s tests/test_phase2_commentary.py
"""

import asyncio
import json
import logging
import sys
import time
from pathlib import Path

import httpx
import pytest

from src.agents.commentary_agent import CommentaryAgent, gate
from src.collectors import fotmob
from src.config import get_settings
from src.db import mongo
from src.db import redis_client as rc
from src.graph import builder

SAMPLE = Path("samples/fotmob_sample.json")
AUDIO_FILE = Path("samples/test_drury.mp3")


def llm_available() -> bool:
    s = get_settings()
    if s.gemini_api_key and s.llm_provider in ("auto", "gemini"):
        return True
    try:
        return httpx.get(f"{s.ollama_base_url}/api/tags", timeout=2).status_code == 200
    except httpx.TransportError:
        return False


async def wait_for_subscriber(channel: str, timeout: float = 10) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        counts = await rc.get_redis().pubsub_numsub(channel)
        if counts and counts[0][1] >= 1:
            return
        await asyncio.sleep(0.1)
    raise TimeoutError(f"nobody subscribed to {channel}")


async def run() -> dict:
    raw = json.loads(SAMPLE.read_text(encoding="utf-8"))
    print("[ingest]", await builder.ingest(raw))
    match_id = int(raw["general"]["matchId"])
    shots = fotmob.parse_shots(raw)
    goal = next(s for s in shots if s.result == "Goal")
    quiet = next(s for s in shots if (s.expected_goals or 0) <= 0.15 and s.minute < 85 and s.result != "Goal")
    ticker_goal = next(c for c in fotmob.parse_commentary(raw)  # same goal, from the live ticker
                       if c.event_type == "g" and (c.minute, c.minute_added) == (goal.minute, goal.minute_added))
    assert gate(goal) == ["goal"] and gate(ticker_goal) == ["goal"] and gate(quiet) is None
    sent = [quiet, goal, ticker_goal]  # expect: gated out, one line, deduplicated

    AUDIO_FILE.unlink(missing_ok=True)
    await rc.get_redis().delete(f"match:{match_id}:goal_lines")  # fresh goal claims for this run
    agent = CommentaryAgent(match_id, audio_file=AUDIO_FILE)
    print(f"[agent] llm={agent.llm.name} voice={agent.settings.tts_voice}")
    audio_sub = rc.get_redis().pubsub()
    await audio_sub.subscribe(rc.audio_channel(match_id))
    task = asyncio.create_task(agent.run())
    try:
        await wait_for_subscriber(rc.events_channel(match_id))
        for ev in sent:
            await rc.publish_event(match_id, ev)

        deadline = time.monotonic() + 300
        while agent.processed < len(sent) and not agent.errors and time.monotonic() < deadline:
            if task.done():
                task.result()
            await asyncio.sleep(0.2)
        assert not agent.errors, f"agent errors: {agent.errors}"
        assert agent.processed == len(sent), f"agent processed {agent.processed}/{len(sent)} within 300s"

        lines = []  # drain match:{id}:audio for 2s (subscribe acks come back as None)
        drain_until = time.monotonic() + 2
        while time.monotonic() < drain_until:
            msg = await audio_sub.get_message(ignore_subscribe_messages=True, timeout=0.5)
            if msg:
                lines.append(json.loads(msg["data"]))
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await audio_sub.aclose()
        await rc.close_redis()
        await mongo.close_mongo()

    print(f"[agent] sent {len(sent)} events (low-xG shot, goal shot, ticker goal) -> {len(lines)} line(s)")
    assert len(lines) == 1, f"expected exactly 1 line, got {[l['event_id'] for l in lines]}"
    line = lines[0]
    assert line["event_id"] == goal.event_id, f"line was for {line['event_id']}, not the goal shot"
    assert len(line["drury_text"].split()) <= 25
    assert AUDIO_FILE.exists() and AUDIO_FILE.stat().st_size > 1000
    return line


def print_line(line: dict) -> None:
    print("\n[match:{id}:audio]")
    for k in ("event_id", "minute", "raw_text", "drury_text", "audio_path"):
        print(f"   {k:<10} {line[k]}")
    print(f"   mp3 size   {AUDIO_FILE.stat().st_size} bytes")


@pytest.mark.skipif(not llm_available(), reason="no LLM: set GEMINI_API_KEY or start Ollama")
def test_commentary_agent_goal() -> None:
    print_line(asyncio.run(run()))


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    sys.stdout.reconfigure(encoding="utf-8")
    if not llm_available():
        sys.exit("No LLM available: set GEMINI_API_KEY in .env or start Ollama at OLLAMA_BASE_URL")
    print_line(asyncio.run(run()))
    print("\nPHASE 2 COMMENTARY VERIFICATION PASSED")
