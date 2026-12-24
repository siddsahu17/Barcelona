"""Read-only tactical graph for one team in one match: player nodes + PASSES_TO / ASSISTED edges."""

from src.graph.builder import get_graph

_TEAMS_Q = """
MATCH (t:Team)-[r:PLAYED_IN]->(:Match {id: $mid}) RETURN t.id, t.name, r.side, r.formation"""

_NODES_Q = """
MATCH (p:Player)-[r:PLAYED_IN]->(:Match {id: $mid}) WHERE r.team_id = $tid
OPTIONAL MATCH (p)-[:HAS_SHOT]->(s:ShotEvent {match_id: $mid})
OPTIONAL MATCH (p)-[:ASSISTED]->(a:ShotEvent {match_id: $mid})
RETURN p.id, p.name, r.shirt_number, r.role, r.rating, r.minutes, r.xG, r.xA, r.layout_x, r.layout_y,
       count(DISTINCT s), count(DISTINCT CASE WHEN s.result = 'Goal' THEN s END), count(DISTINCT a)"""

_ASSIST_Q = """
MATCH (a:Player)-[:ASSISTED]->(s:ShotEvent {match_id: $mid, team_id: $tid})<-[:HAS_SHOT]-(p:Player)
RETURN a.id, p.id, s.minute, s.minute_added ORDER BY s.minute"""

_PASS_Q = """
MATCH (a:Player)-[r:PASSES_TO {match_id: $mid}]->(b:Player)
MATCH (a)-[ra:PLAYED_IN]->(:Match {id: $mid}) WHERE ra.team_id = $tid
RETURN a.id, b.id, r.count"""

_COLS = ["player_id", "name", "shirt_number", "role", "rating", "minutes", "xG", "xA",
         "layout_x", "layout_y", "shots", "goals", "assists"]


def tactical_graph(match_id: int, team_id: int | None = None) -> dict:
    g = get_graph()
    teams = g.ro_query(_TEAMS_Q, {"mid": match_id}).result_set
    if not teams:
        raise LookupError(f"match {match_id} is not in the graph")
    if team_id is None:  # default: Barcelona if playing, else the home side
        team = next((t for t in teams if "barcelona" in t[1].lower()), None) or \
            next(t for t in teams if t[2] == "home")
    else:
        team = next((t for t in teams if t[0] == team_id), None)
        if team is None:
            raise LookupError(f"team {team_id} did not play match {match_id}")
    params = {"mid": match_id, "tid": team[0]}
    nodes = [dict(zip(_COLS, row)) for row in g.ro_query(_NODES_Q, params).result_set]
    nodes = [n for n in nodes if n["role"] == "starter" or n["minutes"]]  # drop unused subs
    passes = [{"source": a, "target": b, "type": "pass", "weight": c}
              for a, b, c in g.ro_query(_PASS_Q, params).result_set]
    assists = [{"source": a, "target": b, "type": "assist", "weight": 1,
                "minute": f"{m}+{add}" if add is not None and add >= 0 else str(m)}
               for a, b, m, add in g.ro_query(_ASSIST_Q, params).result_set]
    return {"match_id": match_id, "team_id": team[0], "team_name": team[1], "formation": team[3],
            "nodes": nodes, "edges": passes + assists, "pass_network_available": bool(passes),
            "teams": [{"team_id": t[0], "name": t[1], "side": t[2]} for t in teams]}
