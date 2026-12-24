"""Async FotMob client + parsers into canonical models.

FotMob's /api/data/* JSON endpoints are behind a Cloudflare Turnstile challenge
(403 {"code":"TURNSTILE_SILENT"}). The public match page embeds the same matchDetails
payload (general/header/content) in its Next.js __NEXT_DATA__ script, so we read that.
Commentary is served separately from data.fotmob.com.

Field paths below are verified against samples/fotmob_sample.json.
"""

import argparse
import asyncio
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from src.config import get_settings
from src.schemas.models import (
    CommentaryEntry,
    LiveMatchState,
    MatchInfo,
    PlayerMatchStats,
    ShotEvent,
    TeamLiveStats,
    TeamSheet,
    make_event_id,
    minute_label,
    slug,
)

log = logging.getLogger("collectors.fotmob")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en",
}
_NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
_STAT_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*(?:\((\d+)%\))?\s*$")
MATCH_KEYS = ("general", "header", "content")


class FotMobError(RuntimeError):
    pass


# ---------------------------------------------------------------- fetch

def new_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(headers=HEADERS, timeout=get_settings().http_timeout_s, follow_redirects=True)


async def fetch_match_details(client: httpx.AsyncClient, match_id: int) -> dict:
    """Return the matchDetails payload {general, header, content} for one match."""
    resp = await client.get(f"{get_settings().fotmob_web_url}/match/{match_id}")
    if resp.status_code != 200:
        log.error("fotmob match page failed match_id=%s status=%s", match_id, resp.status_code)
        resp.raise_for_status()

    m = _NEXT_DATA_RE.search(resp.text)
    if not m:
        raise FotMobError(f"match_id={match_id}: __NEXT_DATA__ script not found in page")
    page_props = json.loads(m.group(1))["props"]["pageProps"]

    missing = [k for k in MATCH_KEYS if k not in page_props]
    if missing:
        raise FotMobError(f"match_id={match_id}: pageProps missing keys {missing}")
    if str(page_props["general"]["matchId"]) != str(match_id):
        raise FotMobError(f"match_id={match_id}: page returned matchId={page_props['general']['matchId']}")
    return {k: page_props[k] for k in MATCH_KEYS}


async def fetch_commentary(client: httpx.AsyncClient, match_id: int, lang: str = "en") -> dict:
    """Return the live-ticker feed {Lang, HometeamId, AwayteamId, Events[...], ...}."""
    resp = await client.get(f"{get_settings().fotmob_data_url}/webcl/ltc/gsm/{match_id}_{lang}.json.gz",
                            headers={"Accept": "application/json"})
    if resp.status_code != 200:
        log.error("fotmob commentary failed match_id=%s status=%s", match_id, resp.status_code)
        resp.raise_for_status()
    return resp.json()


async def fetch_match(client: httpx.AsyncClient, match_id: int) -> dict:
    """Match details plus commentary under 'commentary' — the shape saved in samples/."""
    details, commentary = await asyncio.gather(fetch_match_details(client, match_id),
                                               fetch_commentary(client, match_id))
    return {**details, "commentary": commentary}


# ---------------------------------------------------------------- parse

def parse_stat_value(value: Any) -> tuple[float | None, int | None]:
    """FotMob stat values are mixed: 61 | "3.05" | "684 (93%)" | None -> (number, percent)."""
    if value is None or isinstance(value, bool):
        return None, None
    if isinstance(value, (int, float)):
        return value, None
    m = _STAT_RE.match(str(value))
    if not m:
        log.warning("unparsed fotmob stat value=%r", value)
        return None, None
    number = float(m.group(1))
    return (int(number) if number.is_integer() and "." not in m.group(1) else number,
            int(m.group(2)) if m.group(2) else None)


def _team_stats(raw: dict) -> dict[str, list]:
    """Flatten content.stats.Periods.All.stats[*].stats[*] into {key: [home, away]} (first wins)."""
    out: dict[str, list] = {}
    periods = (raw["content"].get("stats") or {}).get("Periods") or {}
    for group in (periods.get("All") or {}).get("stats", []):
        for stat in group.get("stats", []):
            if stat.get("type") != "title" and stat.get("key") not in out:
                out[stat["key"]] = stat.get("stats") or [None, None]
    return out


def parse_match_info(raw: dict) -> MatchInfo:
    general, lineup = raw["general"], raw["content"].get("lineup") or {}
    scores = {t["id"]: t.get("score") or 0 for t in raw["header"]["teams"]}

    def sheet(side: str) -> TeamSheet:
        team = general[f"{side}Team"]
        lu = lineup.get(f"{side}Team") or {}
        coach = lu.get("coach") or {}
        return TeamSheet(team_id=team["id"], name=team["name"], side=side, score=scores.get(team["id"], 0),
                         formation=lu.get("formation"), manager_id=coach.get("id"),
                         manager_name=coach.get("name"))

    return MatchInfo(
        match_id=int(general["matchId"]), name=general["matchName"], league_id=general["leagueId"],
        league=general["leagueName"], round=general.get("matchRound"),
        kickoff_utc=raw["header"]["status"]["utcTime"], finished=bool(general.get("finished")),
        home=sheet("home"), away=sheet("away"),
    )


def _assists_by_shot(raw: dict) -> dict[int, tuple[int, str]]:
    """shot id -> (assist player id, name), from matchFacts goal events linked via shotmapEvent.id."""
    out = {}
    for e in ((raw["content"].get("matchFacts") or {}).get("events") or {}).get("events") or []:
        shot = e.get("shotmapEvent") or {}
        if e.get("type") == "Goal" and shot.get("id") and e.get("assistPlayerId"):
            out[shot["id"]] = (e["assistPlayerId"], e.get("assistInput"))
    return out


def parse_shots(raw: dict) -> list[ShotEvent]:
    match_id = int(raw["general"]["matchId"])
    assists = _assists_by_shot(raw)
    shots = []
    for s in (raw["content"].get("shotmap") or {}).get("shots") or []:
        assist_id, assist_name = assists.get(s["id"], (None, None))
        shots.append(ShotEvent(
            event_id=make_event_id(match_id, minute_label(s["min"], s.get("minAdded")), "shot",
                                   s["playerId"], s["id"]),
            match_id=match_id,
            shot_id=s["id"],
            team_id=s["teamId"],
            player_id=s["playerId"],
            player_name=s["playerName"],
            minute=s["min"],
            minute_added=s.get("minAdded"),
            period=s["period"],
            x=s["x"],
            y=s["y"],
            expected_goals=s.get("expectedGoals"),
            expected_goals_on_target=s.get("expectedGoalsOnTarget"),
            result=s["eventType"],
            situation=s["situation"],
            shot_type=s.get("shotType"),
            is_on_target=bool(s.get("isOnTarget")),
            is_blocked=bool(s.get("isBlocked")),
            is_own_goal=bool(s.get("isOwnGoal")),
            assist_player_id=assist_id,
            assist_player_name=assist_name,
        ))
    return shots


def _player_stat_values(raw: dict) -> dict[int, dict[str, Any]]:
    """player id -> {stat key: value} from content.playerStats[id].stats[*].stats{title: {key, stat}}."""
    out: dict[int, dict[str, Any]] = {}
    for pid, p in (raw["content"].get("playerStats") or {}).items():
        values = {}
        for group in p.get("stats") or []:
            for item in (group.get("stats") or {}).values():
                if item.get("key") and item["key"] not in values:
                    values[item["key"]] = (item.get("stat") or {}).get("value")
        out[int(pid)] = values
    return out


def parse_players(raw: dict) -> list[PlayerMatchStats]:
    match_id = int(raw["general"]["matchId"])
    lineup = raw["content"].get("lineup") or {}
    stat_values = _player_stat_values(raw)
    players = []
    for side in ("homeTeam", "awayTeam"):
        team = lineup.get(side) or {}
        for role, group in (("starter", "starters"), ("sub", "subs")):
            for p in team.get(group) or []:
                shirt = p.get("shirtNumber")
                sv = stat_values.get(p["id"], {})
                layout = p.get("horizontalLayout") or {}
                players.append(PlayerMatchStats(
                    match_id=match_id,
                    player_id=p["id"],
                    name=p["name"],
                    shirt_number=str(shirt) if shirt not in (None, "") else None,
                    rating=(p.get("performance") or {}).get("rating"),
                    team_id=team["id"],
                    team_name=team["name"],
                    role=role,
                    minutes_played=sv.get("minutes_played"),
                    expected_goals=sv.get("expected_goals"),
                    expected_assists=sv.get("expected_assists"),
                    layout_x=layout.get("x"),
                    layout_y=layout.get("y"),
                ))
    return players


def parse_commentary(raw: dict) -> list[CommentaryEntry]:
    match_id = int(raw["general"]["matchId"])
    entries = []
    for e in (raw.get("commentary") or {}).get("Events") or []:
        added = e.get("ElapsedPlus")
        added = added if added is not None and added >= 0 else None
        entries.append(CommentaryEntry(
            event_id=make_event_id(match_id, minute_label(e["Elapsed"], added), e["IncidentCode"],
                                   None, e["MessageId"]),  # ticker events carry no player id
            match_id=match_id,
            message_id=e["MessageId"],
            minute=e["Elapsed"],
            minute_added=added,
            event_type=slug(e["IncidentCode"]),
            text=e.get("Description") or "",
            is_highlight=bool(e.get("IncludeInHighlight")),
        ))
    return entries


def parse_live_state(raw: dict, shots: list[ShotEvent], commentary: list[CommentaryEntry]) -> LiveMatchState:
    general, status = raw["general"], raw["header"]["status"]
    scores = {t["id"]: t.get("score") or 0 for t in raw["header"]["teams"]}
    stats = _team_stats(raw)

    def side(idx: int, team: dict) -> TeamLiveStats:
        def val(key: str) -> tuple[float | None, int | None]:
            pair = stats.get(key) or [None, None]
            return parse_stat_value(pair[idx])

        acc_passes, acc_pct = val("accurate_passes")
        possession, xg = val("BallPossesion")[0], val("expected_goals")[0]
        shots_n, sot, passes = val("total_shots")[0], val("ShotsOnTarget")[0], val("passes")[0]
        corners = val("corners")[0]
        return TeamLiveStats(
            team_id=team["id"], name=team["name"], score=scores.get(team["id"], 0),
            possession=None if possession is None else int(possession),
            xg=None if xg is None else float(xg),
            shots=None if shots_n is None else int(shots_n),
            shots_on_target=None if sot is None else int(sot),
            passes=None if passes is None else int(passes),
            accurate_passes=None if acc_passes is None else int(acc_passes),
            pass_accuracy=acc_pct,
            corners=None if corners is None else int(corners),
        )

    # Clock: latest minute seen across shots/commentary (header carries no clock once finished).
    marks = [(s.minute, s.minute_added or 0) for s in shots] + \
            [(c.minute, c.minute_added or 0) for c in commentary if c.minute > 0]
    latest = max(marks) if marks else None
    if status.get("reason", {}).get("short"):
        state = status["reason"]["short"]
    else:
        state = "LIVE" if status.get("started") and not status.get("finished") else "NS"

    return LiveMatchState(
        match_id=int(general["matchId"]),
        league=general["leagueName"],
        kickoff_utc=status["utcTime"],
        status=state,
        started=bool(status.get("started")),
        finished=bool(status.get("finished")),
        minute=minute_label(latest[0], latest[1] or None) if latest else None,
        home=side(0, general["homeTeam"]),
        away=side(1, general["awayTeam"]),
    )


@dataclass(frozen=True)
class ParsedMatch:
    info: MatchInfo
    state: LiveMatchState
    shots: list[ShotEvent]
    players: list[PlayerMatchStats]
    commentary: list[CommentaryEntry]

    @property
    def events(self) -> list[ShotEvent | CommentaryEntry]:
        return [*self.shots, *self.commentary]


def parse_match(raw: dict) -> ParsedMatch:
    """Normalize one payload (details + commentary) into every canonical model."""
    shots, commentary = parse_shots(raw), parse_commentary(raw)
    return ParsedMatch(info=parse_match_info(raw), state=parse_live_state(raw, shots, commentary),
                       shots=shots, players=parse_players(raw), commentary=commentary)


async def _main(match_id: int, out: Path) -> None:
    async with new_client() as client:
        data = await fetch_match(client, match_id)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("saved match_id=%s (%s) commentary_events=%d bytes=%d -> %s",
             match_id, data["general"]["matchName"], len(data["commentary"]["Events"]),
             out.stat().st_size, out)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(description="Fetch one FotMob match (details + commentary) to samples/")
    p.add_argument("--match-id", type=int, default=5868175)  # Barcelona 3-0 Real Sociedad, 2026-12-19
    p.add_argument("--out", type=Path, default=Path("samples/fotmob_sample.json"))
    a = p.parse_args()
    asyncio.run(_main(a.match_id, a.out))
