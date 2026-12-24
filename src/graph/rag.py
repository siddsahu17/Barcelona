"""Hybrid GraphRAG copilot: routed read-only Cypher (FalkorDB) + FAISS commentary retrieval + grounded LLM.

Questions are routed by intent to a fixed library of parameterised Cypher templates executed with
GRAPH.RO_QUERY (the server rejects any write). No LLM-written Cypher, so no injection or invented labels.
"""

import asyncio
import logging
import re
from dataclasses import dataclass, field

import faiss
from falkordb import Graph

from src.agents.llm import LLM, make_llm
from src.agents.style_rag import DIM, embed
from src.db import mongo
from src.graph.builder import get_graph
from src.schemas.models import CommentaryEntry, minute_label

log = logging.getLogger("graph.rag")

QUERIES: dict[str, str] = {
    "match": """
        MATCH (t:Team)-[r:PLAYED_IN]->(m:Match {id: $mid})
        OPTIONAL MATCH (t)-[:MANAGED_BY]->(mgr:Manager)
        RETURN m.name AS match, t.name AS team, r.side AS side, r.score AS goals,
               r.formation AS formation, mgr.name AS manager ORDER BY r.side DESC""",
    "goals": """
        MATCH (m:Match {id: $mid})-[:HAS_SHOT]->(s:ShotEvent {result: 'Goal'})<-[:HAS_SHOT]-(p:Player)
        MATCH (t:Team) WHERE t.id = s.team_id
        OPTIONAL MATCH (a:Player)-[:ASSISTED]->(s)
        RETURN s.minute AS minute, s.minute_added AS added, t.name AS team, p.name AS scorer,
               a.name AS assist, s.xG AS xG, s.situation AS situation ORDER BY s.minute, s.minute_added""",
    "top_rated": """
        MATCH (p:Player)-[r:PLAYED_IN]->(m:Match {id: $mid}) WHERE r.rating IS NOT NULL
        MATCH (t:Team) WHERE t.id = r.team_id
        RETURN p.name AS player, t.name AS team, r.rating AS rating, r.minutes AS minutes,
               r.xG AS xG, r.xA AS xA ORDER BY r.rating DESC LIMIT 5""",
    "shots": """
        MATCH (m:Match {id: $mid})-[:HAS_SHOT]->(s:ShotEvent)
        MATCH (t:Team) WHERE t.id = s.team_id
        RETURN t.name AS team, count(s) AS shots, round(sum(s.xG) * 100) / 100 AS total_xG,
               sum(CASE WHEN s.result = 'Goal' THEN 1 ELSE 0 END) AS goals ORDER BY shots DESC""",
    "players": """
        MATCH (p:Player)-[r:PLAYED_IN]->(m:Match {id: $mid}) WHERE p.id IN $pids
        MATCH (t:Team) WHERE t.id = r.team_id
        OPTIONAL MATCH (p)-[:HAS_SHOT]->(s:ShotEvent {match_id: $mid})
        OPTIONAL MATCH (p)-[:ASSISTED]->(g:ShotEvent {match_id: $mid})
        RETURN p.name AS player, t.name AS team, r.role AS role, r.rating AS rating, r.minutes AS minutes,
               r.xG AS xG, r.xA AS xA, count(DISTINCT s) AS shots,
               count(DISTINCT CASE WHEN s.result = 'Goal' THEN s END) AS goals,
               count(DISTINCT g) AS assists""",
}
_ROSTER_Q = "MATCH (p:Player)-[:PLAYED_IN]->(:Match {id: $mid}) RETURN p.id, p.name"
_LATEST_MATCH_Q = "MATCH (m:Match) RETURN m.id ORDER BY m.kickoff_utc DESC LIMIT 1"

INTENTS = {
    "goals": re.compile(r"\b(goals?|scor\w*|assist\w*|net(ted)?|finish\w*)\b", re.I),
    "top_rated": re.compile(r"\b(rat(ed|ing|ings)|best|star|motm|man of the match|player of the match|standout)\b", re.I),
    "shots": re.compile(r"\b(shots?|xg|expected goals|chances?|attempts?)\b", re.I),
}

SYSTEM_PROMPT = (
    "You are the Culer Nation match analyst. Answer the QUESTION using ONLY the GRAPH FACTS tables and "
    "COMMENTARY excerpts provided. Never add players, numbers, scores or events that are not in them. "
    "Answer every part of the question. If the context does not contain an answer, say so plainly. "
    "Be clear and concise (under 90 words), "
    "plain prose, no markdown tables."
)
_NUM = r"\d+(?:\.\d+)?"


@dataclass
class Retrieval:
    match_id: int
    cypher: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)
    commentary: list[CommentaryEntry] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)


def _table(name: str, header: list[str], rows: list[list]) -> str:
    fmt = lambda v: "—" if v is None else (f"{v:.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else str(v))
    return "\n".join([f"## {name}", " | ".join(header), *(" | ".join(fmt(v) for v in r) for r in rows)])


class GraphRAG:
    def __init__(self, llm: LLM | None = None, graph: Graph | None = None) -> None:
        self.llm = llm or make_llm()
        self.graph = graph or get_graph()
        self._indexes: dict[int, tuple[faiss.IndexFlatIP, list[CommentaryEntry]]] = {}

    # ------------------------------------------------------------ graph
    def _ro(self, query: str, params: dict) -> tuple[list[str], list[list]]:
        res = self.graph.ro_query(query, params)
        return [h[1] if isinstance(h, (list, tuple)) else h for h in res.header], res.result_set

    def route(self, question: str, roster: list[tuple[int, str]]) -> tuple[list[str], list[int]]:
        intents = [name for name, rx in INTENTS.items() if rx.search(question)]
        q = question.lower()
        pids = [pid for pid, name in roster
                if name.lower() in q or any(len(part) >= 4 and re.search(rf"\b{re.escape(part.lower())}\b", q)
                                            for part in name.split())]
        if pids:
            intents.append("players")
        return ["match", *(intents or ["goals", "top_rated", "shots"])], pids

    def _graph_retrieve(self, question: str, match_id: int | None) -> Retrieval:
        if match_id is None:
            rows = self._ro(_LATEST_MATCH_Q, {})[1]
            if not rows:
                raise LookupError("the graph has no matches yet")
            match_id = rows[0][0]
        roster = [(r[0], r[1]) for r in self._ro(_ROSTER_Q, {"mid": match_id})[1]]
        if not roster:
            raise LookupError(f"match {match_id} is not in the graph")
        intents, pids = self.route(question, roster)
        out = Retrieval(match_id=match_id)
        for name in intents:
            params = {"mid": match_id, "pids": pids} if name == "players" else {"mid": match_id}
            header, rows = self._ro(QUERIES[name], params)
            out.cypher.append(" ".join(QUERIES[name].split()))
            out.tables.append(_table(name, header, rows))
            out.sources.append(f"graph:{name}")
        return out

    # ------------------------------------------------------------ commentary
    async def _commentary(self, question: str, match_id: int, k: int = 4) -> list[CommentaryEntry]:
        if match_id not in self._indexes:
            entries = [c for c in await mongo.get_commentary(match_id) if c.text.strip()]
            index = faiss.IndexFlatIP(DIM)
            if entries:
                index.add(embed([c.text for c in entries]))
            self._indexes[match_id] = (index, entries)
        index, entries = self._indexes[match_id]
        if not entries:
            return []
        _, ids = index.search(embed([question]), min(k, len(entries)))
        return [entries[i] for i in ids[0] if i >= 0]

    # ------------------------------------------------------------ answer
    async def ask(self, question: str, match_id: int | None = None) -> dict:
        r = await asyncio.to_thread(self._graph_retrieve, question, match_id)
        r.commentary = await self._commentary(question, r.match_id)
        r.sources += [f"commentary:{c.event_id}" for c in r.commentary]
        context = "\n\n".join(r.tables) + "\n\nCOMMENTARY:\n" + "\n".join(
            f"- [{minute_label(c.minute, c.minute_added)}'] {c.text}" for c in r.commentary)
        prompt = f"QUESTION: {question}\n\nGRAPH FACTS:\n{context}\n\nAnswer:"
        known = set(re.findall(_NUM, context))
        feedback = ""
        for attempt in (1, 2, 3):
            answer = (await self.llm.generate(SYSTEM_PROMPT, prompt + feedback)).strip()
            bad = [n for n in re.findall(_NUM, answer) if n not in known]
            if answer and not bad:
                return {"answer": answer, "cypher_used": ";\n".join(r.cypher), "sources": r.sources}
            log.warning("rag answer attempt=%d rejected numbers=%s: %r", attempt, bad, answer[:200])
            feedback = f"\n\n(Rejected: numbers {bad} are not in the context. Use only given numbers.)"
        raise ValueError("no grounded answer after 3 attempts")
