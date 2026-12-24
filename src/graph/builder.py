"""Idempotent FalkorDB knowledge-graph builder (all writes are MERGE on stable ids).

Graph model
  (:Team)-[:PLAYED_IN {side, score, formation}]->(:Match)
  (:Team)-[:MANAGED_BY]->(:Manager)
  (:Player)-[:PLAYED_IN {team_id, role, shirt_number, rating, minutes, xG, xA}]->(:Match)
  (:Match)-[:HAS_SHOT]->(:ShotEvent)<-[:HAS_SHOT]-(:Player)
  (:Player)-[:ASSISTED]->(:ShotEvent)              goals with a credited assist
  (:Player)-[:PASSES_TO {match_id, count}]->(:Player)   via merge_passes(), awaiting a pass feed

CLI: uv run python -m src.graph.builder --sample   (loads samples/fotmob_sample.json into Mongo + graph)
"""

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from falkordb import FalkorDB, Graph
from redis.exceptions import ResponseError

from src.collectors import fotmob
from src.config import get_settings
from src.db import mongo
from src.schemas.models import MatchInfo, PlayerMatchStats, ShotEvent

log = logging.getLogger("graph.builder")

INDEXES = [("Team", "id"), ("Player", "id"), ("Manager", "id"), ("Match", "id"), ("ShotEvent", "event_id")]


def get_graph() -> Graph:
    s = get_settings()
    return FalkorDB(host=s.falkordb_host, port=s.falkordb_port).select_graph(s.falkordb_graph_name)


def ensure_indexes(g: Graph) -> None:
    for label, prop in INDEXES:
        try:
            g.query(f"CREATE INDEX FOR (n:{label}) ON (n.{prop})")
        except ResponseError as exc:
            if "already indexed" not in str(exc):
                raise


def merge_match(g: Graph, info: MatchInfo) -> None:
    g.query(
        """
        MERGE (m:Match {id: $match_id})
        SET m.name = $name, m.league = $league, m.round = $round, m.kickoff_utc = $kickoff,
            m.home_score = $home_score, m.away_score = $away_score, m.finished = $finished
        WITH m
        UNWIND $teams AS t
        MERGE (team:Team {id: t.team_id}) SET team.name = t.name
        MERGE (team)-[r:PLAYED_IN]->(m) SET r.side = t.side, r.score = t.score, r.formation = t.formation
        WITH team, t WHERE t.manager_id IS NOT NULL
        MERGE (mgr:Manager {id: t.manager_id}) SET mgr.name = t.manager_name
        MERGE (team)-[:MANAGED_BY]->(mgr)
        """,
        {"match_id": info.match_id, "name": info.name, "league": info.league, "round": info.round,
         "kickoff": info.kickoff_utc, "home_score": info.home.score, "away_score": info.away.score,
         "finished": info.finished, "teams": [info.home.model_dump(), info.away.model_dump()]},
    )


def merge_players(g: Graph, match_id: int, players: Sequence[PlayerMatchStats]) -> None:
    g.query(
        """
        MATCH (m:Match {id: $match_id})
        UNWIND $players AS p
        MERGE (pl:Player {id: p.player_id}) SET pl.name = p.name
        MERGE (pl)-[r:PLAYED_IN]->(m)
        SET r.team_id = p.team_id, r.role = p.role, r.shirt_number = p.shirt_number,
            r.rating = p.rating, r.minutes = p.minutes_played,
            r.xG = p.expected_goals, r.xA = p.expected_assists,
            r.layout_x = p.layout_x, r.layout_y = p.layout_y
        """,
        {"match_id": match_id, "players": [p.model_dump() for p in players]},
    )


def merge_shots(g: Graph, match_id: int, shots: Sequence[ShotEvent]) -> None:
    g.query(
        """
        MATCH (m:Match {id: $match_id})
        UNWIND $shots AS s
        MERGE (sh:ShotEvent {event_id: s.event_id})
        SET sh.match_id = s.match_id, sh.minute = s.minute, sh.minute_added = s.minute_added,
            sh.team_id = s.team_id, sh.xG = s.expected_goals, sh.xGOT = s.expected_goals_on_target,
            sh.x = s.x, sh.y = s.y, sh.result = s.result, sh.situation = s.situation,
            sh.shot_type = s.shot_type, sh.period = s.period
        MERGE (m)-[:HAS_SHOT]->(sh)
        MERGE (pl:Player {id: s.player_id}) ON CREATE SET pl.name = s.player_name
        MERGE (pl)-[:HAS_SHOT]->(sh)
        WITH sh, s WHERE s.assist_player_id IS NOT NULL
        MERGE (a:Player {id: s.assist_player_id}) ON CREATE SET a.name = s.assist_player_name
        MERGE (a)-[:ASSISTED]->(sh)
        """,
        {"match_id": match_id, "shots": [s.model_dump() for s in shots]},
    )


def merge_passes(g: Graph, match_id: int, passes: Sequence[tuple[int, int, int]]) -> None:
    """(passer_id, receiver_id, count) rows from a future Understat/WhoScored pass feed."""
    g.query(
        """
        UNWIND $passes AS row
        MERGE (a:Player {id: row[0]})
        MERGE (b:Player {id: row[1]})
        MERGE (a)-[r:PASSES_TO {match_id: $match_id}]->(b) SET r.count = row[2]
        """,
        {"match_id": match_id, "passes": [list(p) for p in passes]},
    )


def merge_parsed(pm: fotmob.ParsedMatch, g: Graph | None = None) -> None:
    """Write one parsed match into the graph (sync; call via asyncio.to_thread from async code)."""
    g = g or get_graph()
    ensure_indexes(g)
    merge_match(g, pm.info)
    merge_players(g, pm.info.match_id, pm.players)
    merge_shots(g, pm.info.match_id, pm.shots)


async def persist(pm: fotmob.ParsedMatch, raw: dict | None,
                  events: Sequence | None = None) -> tuple[int, int]:
    """Upsert match + events (default: all) into MongoDB and MERGE into FalkorDB. Safe to re-run."""
    await mongo.ensure_indexes()
    await mongo.upsert_match(pm.info, pm.state, pm.players, raw_snapshot=raw)
    counts = await mongo.upsert_events(pm.events if events is None else events)
    await asyncio.to_thread(merge_parsed, pm)
    return counts


async def ingest(raw: dict) -> dict:
    """Parse one FotMob payload and write it to MongoDB and FalkorDB. Safe to re-run."""
    pm = fotmob.parse_match(raw)
    inserted, existing = await persist(pm, raw)
    return {"match": pm.info.name, "events_inserted": inserted, "events_already_present": existing,
            "players": len(pm.players), "shots": len(pm.shots)}


def report(g: Graph, match_id: int, team_id: int) -> None:
    print("\n-- Goal scorers & assists")
    q = g.query(
        """
        MATCH (m:Match {id: $mid})-[:HAS_SHOT]->(s:ShotEvent {result: 'Goal', team_id: $tid})<-[:HAS_SHOT]-(p:Player)
        OPTIONAL MATCH (a:Player)-[:ASSISTED]->(s)
        RETURN s.minute, p.name, a.name, s.xG, s.situation ORDER BY s.minute
        """, {"mid": match_id, "tid": team_id})
    for minute, scorer, assist, xg, situation in q.result_set:
        print(f"   {minute:>3}'  {scorer:<16} assist: {assist or '—':<12} xG {xg:.2f}  {situation}")

    print("\n-- Top-rated players")
    q = g.query(
        """
        MATCH (p:Player)-[r:PLAYED_IN]->(m:Match {id: $mid})
        WHERE r.team_id = $tid AND r.rating IS NOT NULL
        RETURN p.name, r.shirt_number, r.rating, r.minutes, r.xG, r.xA ORDER BY r.rating DESC LIMIT 5
        """, {"mid": match_id, "tid": team_id})
    for name, shirt, rating, minutes, xg, xa in q.result_set:
        print(f"   #{shirt:<3} {name:<18} rating {rating:<4} {minutes}'  xG {xg or 0:.2f}  xA {xa or 0:.2f}")

    print("\n-- Graph totals")
    q = g.query("MATCH (n) RETURN labels(n)[0], count(n) ORDER BY labels(n)[0]")
    print("   nodes:", dict(q.result_set))
    q = g.query("MATCH ()-[r]->() RETURN type(r), count(r) ORDER BY type(r)")
    print("   edges:", dict(q.result_set))


async def _main(path: Path) -> None:
    raw = json.loads(path.read_text(encoding="utf-8"))
    try:
        summary = await ingest(raw)
    finally:
        await mongo.close_mongo()
    print("ingested:", summary)
    info = fotmob.parse_match_info(raw)
    barca = next(t for t in (info.home, info.away) if t.name == "Barcelona")
    report(get_graph(), info.match_id, barca.team_id)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description="Load a FotMob payload into MongoDB + FalkorDB")
    p.add_argument("--sample", nargs="?", const=Path("samples/fotmob_sample.json"), type=Path,
                   required=True, help="payload path (default: samples/fotmob_sample.json)")
    asyncio.run(_main(p.parse_args().sample))
