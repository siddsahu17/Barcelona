"""Canonical Pydantic v2 models. Field sources are verified against samples/fotmob_sample.json."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


def minute_label(minute: int, added: int | None) -> str:
    """'90+4' when added time is known (>= 0), else '67'. FotMob uses -1 / None for 'no added time'."""
    return f"{minute}+{added}" if added is not None and added >= 0 else str(minute)


def slug(value: str) -> str:
    """'post_match summary' -> 'post_match_summary'; keeps event_id free of spaces."""
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_") or "unknown"


def make_event_id(match_id: int, minute: str, event_type: str, player_id: int | None, source_id: str | int) -> str:
    """Idempotent key: {match_id}_{minute(+added)}_{event_type}_{player_id_or_0}_{source_id}.

    Whitespace in source_id becomes '_' so ids are URL- and key-safe ('en:post_match_summary:1').
    """
    safe_source = re.sub(r"\s+", "_", str(source_id).strip())
    return f"{match_id}_{minute}_{slug(event_type)}_{player_id or 0}_{safe_source}"


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class TeamSheet(_Model):
    team_id: int
    name: str
    side: Literal["home", "away"]
    score: int
    formation: str | None                  # content.lineup.<side>.formation
    manager_id: int | None                 # content.lineup.<side>.coach.id
    manager_name: str | None


class MatchInfo(_Model):
    match_id: int
    name: str                              # general.matchName
    league_id: int
    league: str
    round: str | None
    kickoff_utc: str
    finished: bool
    home: TeamSheet
    away: TeamSheet


class TeamLiveStats(_Model):
    team_id: int
    name: str
    score: int
    possession: int | None = None          # % — stat key BallPossesion
    xg: float | None = None                # stat key expected_goals ("3.05")
    shots: int | None = None               # stat key total_shots
    shots_on_target: int | None = None     # stat key ShotsOnTarget
    passes: int | None = None              # stat key passes
    accurate_passes: int | None = None     # stat key accurate_passes ("684 (93%)")
    pass_accuracy: int | None = None       # % parsed from accurate_passes
    corners: int | None = None             # stat key corners


class LiveMatchState(_Model):
    match_id: int
    league: str
    kickoff_utc: str
    status: str                            # header.status.reason.short ("FT", "HT", ...) or derived
    started: bool
    finished: bool
    minute: str | None                     # latest event minute seen, e.g. "90+6"
    home: TeamLiveStats
    away: TeamLiveStats


class ShotEvent(_Model):
    event_id: str
    match_id: int
    shot_id: int
    team_id: int
    player_id: int
    player_name: str
    minute: int
    minute_added: int | None
    period: str                            # FirstHalf / SecondHalf / ...
    x: float = Field(description="metres along a 105 m pitch, attacking direction")
    y: float = Field(description="metres across a 68 m pitch")
    expected_goals: float | None
    expected_goals_on_target: float | None
    result: str                            # eventType: Goal / AttemptSaved / Miss / Post
    situation: str                         # RegularPlay / FastBreak / FromCorner / FreeKick / ...
    shot_type: str | None                  # LeftFoot / RightFoot / Header
    is_on_target: bool
    is_blocked: bool
    is_own_goal: bool
    # Goals only, joined from matchFacts.events (type=Goal, shotmapEvent.id == shot id)
    assist_player_id: int | None = None
    assist_player_name: str | None = None


class PlayerMatchStats(_Model):
    match_id: int
    player_id: int
    name: str
    shirt_number: str | None               # FotMob sends a string ("23")
    rating: float | None                   # None for unused substitutes
    team_id: int
    team_name: str
    role: Literal["starter", "sub"]
    # From content.playerStats[<id>] (absent for unused subs)
    minutes_played: int | None = None
    expected_goals: float | None = None
    expected_assists: float | None = None
    # Starters only: content.lineup.<side>.starters[].horizontalLayout (0-1; x = own goal -> opponent goal)
    layout_x: float | None = None
    layout_y: float | None = None


class CommentaryEntry(_Model):
    event_id: str
    match_id: int
    message_id: str
    minute: int
    minute_added: int | None
    event_type: str                        # slug of IncidentCode: g, yc, rc, si, comment, highlight, ...
    text: str
    is_highlight: bool


class DruryLine(_Model):
    """Published to match:{id}:audio by the commentary agent."""
    event_id: str
    match_id: int
    minute: str                            # "90+4"
    raw_text: str                          # the source event, as text
    drury_text: str                        # generated line, <= 25 words
    audio_path: str
