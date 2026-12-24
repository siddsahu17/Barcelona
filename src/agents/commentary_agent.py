"""Drury-style commentary agent: Redis match:{id}:events -> gate -> Style-RAG + LLM -> edge-tts -> match:{id}:audio.

Run: uv run python -m src.agents.commentary_agent --match-id 5868175
"""

import argparse
import asyncio
import json
import logging
import re
import sys
from pathlib import Path

import edge_tts

from src.agents.llm import LLM, make_llm
from src.agents.style_rag import StyleRAG
from src.config import get_settings
from src.db import mongo
from src.db import redis_client as rc
from src.schemas.models import CommentaryEntry, DruryLine, MatchInfo, ShotEvent, minute_label

log = logging.getLogger("agents.commentary")

MAX_WORDS = 25
XG_THRESHOLD = 0.15
LATE_MINUTE = 85
CARD_CODES = {"yc": "yellow card", "rc": "red card"}
_NUM = r"\d+(?:\.\d+)?"

SYSTEM_PROMPT = (
    "You are the voice of a lyrical, poetic football broadcast in the spirit of Peter Drury. "
    f"Write exactly ONE line of live commentary, at most {MAX_WORDS} words. "
    "Use ONLY the names, teams, minute, score and numbers present in FACTS; never invent players, "
    "stadiums, stats, scores or history, and do not add nationalities, nicknames, cities or venues. "
    "Capitalise only names that appear in FACTS. The STYLE references show tone and rhythm only; never copy "
    "their facts or phrases verbatim. No hashtags, emojis or quotation marks. Output the line only."
)


class OutputRejected(ValueError):
    pass


def gate(event: ShotEvent | CommentaryEntry) -> list[str] | None:
    """Style tags if the event deserves commentary, else None.

    Triggers: goals, yellow/red cards, shots with xG > 0.15, or anything from minute 85 on.
    """
    late = event.minute >= LATE_MINUTE
    tags: list[str] = []
    if isinstance(event, ShotEvent):
        if event.result == "Goal":
            tags.append("goal")
        elif (event.expected_goals or 0) > XG_THRESHOLD:
            tags.append("big_chance")
    elif event.event_type == "g":
        tags.append("goal")
    elif event.event_type in CARD_CODES:
        tags.append("card")
    if late:
        tags.append("late_drama")
    return tags or None


def _parse_event(kind: str, data: dict) -> ShotEvent | CommentaryEntry | None:
    if kind == "ShotEvent":
        return ShotEvent.model_validate(data)
    if kind == "CommentaryEntry":
        return CommentaryEntry.model_validate(data)
    log.warning("unknown event kind=%s", kind)
    return None


class CommentaryAgent:
    def __init__(self, match_id: int, llm: LLM | None = None, rag: StyleRAG | None = None,
                 audio_file: Path | None = None) -> None:
        self.match_id = match_id
        self.settings = get_settings()
        self.llm = llm or make_llm()
        self.rag = rag or StyleRAG()
        self.audio_file = audio_file          # fixed output path (tests); default: AUDIO_DIR/<event>.mp3
        self._info: MatchInfo | None = None
        self.processed = 0                    # events consumed by run()
        self.errors: list[str] = []           # per-event failures logged by run()

    async def _match_info(self) -> MatchInfo:
        if self._info is None:
            self._info = await mongo.get_match_info(self.match_id)
            if self._info is None:
                raise LookupError(f"match {self.match_id} not in MongoDB; run the ingest first")
        return self._info

    async def _facts(self, event: ShotEvent | CommentaryEntry) -> tuple[dict, str]:
        """Grounding facts for the LLM and the raw source text, both built only from stored data."""
        info = await self._match_info()
        teams = {info.home.team_id: info.home.name, info.away.team_id: info.away.name}
        minute = minute_label(event.minute, event.minute_added)
        facts: dict = {"home_team": info.home.name, "away_team": info.away.name, "minute": minute}

        if isinstance(event, ShotEvent):
            team = teams.get(event.team_id, "")
            facts.update(player=event.player_name, team=team, outcome=event.result,
                         expected_goals=round(event.expected_goals or 0, 2), situation=event.situation,
                         shot_type=event.shot_type)
            if event.assist_player_name:
                facts["assisted_by"] = event.assist_player_name
            goals = await mongo.goal_shots_until(self.match_id, event.minute, event.minute_added)
            if goals and not any(g.is_own_goal for g in goals):  # own-goal crediting is unverified
                home = sum(g.team_id == info.home.team_id for g in goals)
                facts["score_after_this_moment"] = f"{info.home.name} {home}-{len(goals) - home} {info.away.name}"
            raw = (f"{minute}' {event.player_name} ({team}) — {event.result}, xG {event.expected_goals or 0:.2f}, "
                   f"{event.situation}" + (f", assist {event.assist_player_name}" if event.assist_player_name else ""))
        else:
            facts.update(event=CARD_CODES.get(event.event_type, "goal" if event.event_type == "g" else
                                              event.event_type), match_report=event.text)
            raw = event.text
        return facts, raw

    def _check(self, line: str, facts: dict) -> str:
        line = next((ln.strip() for ln in line.strip().splitlines() if ln.strip()), "")
        line = line.strip("\"'“”‘’ ")
        if not line:
            raise OutputRejected("empty output")
        words = line.split()
        if len(words) > MAX_WORDS:
            raise OutputRejected(f"{len(words)} words (max {MAX_WORDS})")
        source = json.dumps(facts, ensure_ascii=False).lower()
        score_re = re.compile(r"\b(\d+)\s*[-–]\s*(\d+)\b")
        known_scores = {m.groups() for m in score_re.finditer(source)}
        bad_scores = [m.group(0) for m in score_re.finditer(line) if m.groups() not in known_scores]
        if bad_scores:
            raise OutputRejected(f"scoreline not in facts: {bad_scores}")
        known_numbers = set(re.findall(_NUM, source))
        bad_numbers = [n for n in re.findall(_NUM, line) if n not in known_numbers]
        if bad_numbers:
            raise OutputRejected(f"numbers not in facts: {bad_numbers}")
        # Capitalised words mid-sentence are names; each must come from the facts.
        tokens = re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)*|[.!?]", line)
        names = [re.sub(r"['’]s$", "", t) for i, t in enumerate(tokens)
                 if i > 0 and t[:1].isupper() and tokens[i - 1] not in ".!?"]
        unknown = [n for n in names if n.lower() not in source and n != "I"]
        if unknown:
            raise OutputRejected(f"names not in facts: {unknown}")
        return line

    async def write_line(self, event: ShotEvent | CommentaryEntry, tags: list[str]) -> tuple[str, str]:
        facts, raw = await self._facts(event)
        style = self.rag.retrieve(raw, tags, k=3)
        prompt = ("FACTS:\n" + json.dumps(facts, ensure_ascii=False, indent=1) +
                  "\n\nSTYLE references:\n" + "\n".join(f"- {s}" for s in style) + "\n\nLine:")
        feedback = ""
        for attempt in (1, 2, 3):
            out = await self.llm.generate(SYSTEM_PROMPT, prompt + feedback)
            try:
                return self._check(out, facts), raw
            except OutputRejected as exc:
                log.warning("llm=%s attempt=%d rejected (%s): %r", self.llm.name, attempt, exc, out[:200])
                feedback = f"\n\n(Your previous line was rejected: {exc}. Try again.)"
        raise OutputRejected(f"no acceptable line after 3 attempts for {event.event_id}")

    async def synthesize(self, text: str, event_id: str) -> Path:
        path = self.audio_file or self.settings.audio_dir / f"{re.sub(r'[^A-Za-z0-9_+-]', '-', event_id)}.mp3"
        path.parent.mkdir(parents=True, exist_ok=True)
        await edge_tts.Communicate(text, self.settings.tts_voice).save(str(path))
        return path

    async def handle(self, kind: str, data: dict) -> DruryLine | None:
        event = _parse_event(kind, data)
        tags = gate(event) if event else None
        if not tags:
            return None
        minute = minute_label(event.minute, event.minute_added)
        # A goal arrives twice (shotmap shot + ticker "G" entry): first source to claim the minute speaks.
        is_goal = "goal" in tags
        if is_goal and not await rc.claim_goal_line(self.match_id, minute):
            log.info("skip duplicate goal trigger event=%s minute=%s", event.event_id, minute)
            return None
        try:
            text, raw = await self.write_line(event, tags)
            audio = await self.synthesize(text, event.event_id)
        except Exception:
            if is_goal:
                await rc.release_goal_line(self.match_id, minute)
            raise
        line = DruryLine(event_id=event.event_id, match_id=self.match_id, minute=minute,
                         raw_text=raw, drury_text=text, audio_path=audio.as_posix())
        await rc.publish_audio(self.match_id, line)
        log.info("drury line event=%s tags=%s: %s", event.event_id, tags, text)
        return line

    async def run(self) -> None:
        log.info("commentary agent match=%s llm=%s voice=%s", self.match_id, self.llm.name,
                 self.settings.tts_voice)
        async for message in rc.subscribe_events(self.match_id):
            envelope = json.loads(message)
            try:
                await self.handle(envelope["kind"], envelope["data"])
            except Exception as exc:  # one bad event (LLM/TTS outage) must not kill the subscriber
                err = f"event={envelope['data'].get('event_id')} failed: {type(exc).__name__}: {exc}"
                log.error(err)
                self.errors.append(err)
            finally:
                self.processed += 1


async def _main(match_id: int, audio_file: Path | None) -> None:
    try:
        await CommentaryAgent(match_id, audio_file=audio_file).run()
    finally:
        await rc.close_redis()
        await mongo.close_mongo()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Drury-style commentary agent for one match")
    p.add_argument("--match-id", type=int, required=True)
    p.add_argument("--audio-file", type=Path, default=None, help="write every clip to this path")
    a = p.parse_args()
    asyncio.run(_main(a.match_id, a.audio_file))
