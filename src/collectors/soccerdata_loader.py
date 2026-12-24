"""Batch historical loaders via soccerdata (Phase 1: verify clean DataFrames; FBref is skipped).

Run: uv run python -m src.collectors.soccerdata_loader
"""

import argparse
import logging
import sys

import pandas as pd
import soccerdata as sd

log = logging.getLogger("collectors.soccerdata")

LEAGUE = "ESP-La Liga"
SEASON = "2627"
TEAM = "Barcelona"


def load_espn_schedule(league: str = LEAGUE, season: str = SEASON) -> pd.DataFrame:
    """ESPN fixture list: columns date, home_team, away_team, game_id, league_id."""
    return sd.ESPN(leagues=league, seasons=season).read_schedule().reset_index()


def load_understat_team_shots(team: str = TEAM, league: str = LEAGUE, season: str = SEASON) -> pd.DataFrame:
    """Understat shot events for the team's most recent played match."""
    us = sd.Understat(leagues=league, seasons=season)
    schedule = us.read_schedule().reset_index()
    played = schedule[(schedule["is_result"] == True)  # noqa: E712 — nullable boolean column
                      & ((schedule["home_team"] == team) | (schedule["away_team"] == team))]
    if played.empty:
        raise LookupError(f"no played Understat matches for team={team} {league} {season}")
    game_id = int(played.sort_values("date")["game_id"].iloc[-1])
    return us.read_shot_events(match_id=game_id).reset_index()


SOURCES = {
    "espn_schedule": load_espn_schedule,
    "understat_shots": load_understat_team_shots,
}


def run_checks() -> dict[str, pd.DataFrame | Exception]:
    """Run every source; a failing source is logged and returned, never swallowed."""
    results: dict[str, pd.DataFrame | Exception] = {}
    for name, loader in SOURCES.items():
        try:
            df = loader()
            log.info("soccerdata source=%s rows=%d cols=%d", name, len(df), df.shape[1])
            results[name] = df
        except Exception as exc:  # external scrapers fail in many ways; report each one
            log.error("soccerdata source=%s failed: %s: %s", name, type(exc).__name__, exc)
            results[name] = exc
    return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    sys.stdout.reconfigure(encoding="utf-8")
    argparse.ArgumentParser(description="Verify soccerdata sources return clean DataFrames").parse_args()
    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", 20)
    failed = False
    for name, res in run_checks().items():
        print(f"\n=== {name}")
        if isinstance(res, Exception):
            failed = True
            print(f"FAILED: {type(res).__name__}: {res}")
        else:
            print(res.dtypes.to_string())
            print(res.head(5).to_string())
    sys.exit(1 if failed else 0)
