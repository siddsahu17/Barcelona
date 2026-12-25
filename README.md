# Culer Nation — El Cerebro Live

An event-driven football analytics stack built around FC Barcelona (and testable on any live match FotMob covers). It polls live match data, stores it in a cache, a document store and a knowledge graph, generates AI radio commentary with text-to-speech, and serves everything to a real-time React dashboard.

> Unofficial fan project. Not affiliated with FC Barcelona. Match data via FotMob. No club crests or player photos are used.

## What it does

- **Live polling** — a worker reads the FotMob match page every 25 s, diffs it against what it has already seen, and publishes only new events.
- **Real-time dashboard** — shot map sized by xG, cumulative xG momentum, live commentary, squad ratings and match telemetry, all streamed over Server-Sent Events.
- **AI Drury Radio** — an agent turns big moments (goals, cards, big chances, late drama) into a single broadcaster-style line, grounded only in the match facts, and reads it aloud with a neural voice.
- **Replay Mode** — re-broadcasts any stored match minute by minute at a chosen speed, commentary audio included.
- **Tactical graph** — lineup positions and assist links from the knowledge graph, with per-player stats on click.
- **GraphRAG copilot** — ask questions about the match; answers come from read-only Cypher templates plus retrieval over the stored commentary, and numbers not in the data are rejected.

## Architecture

```
FotMob ──► poller ──► Redis (live cache + Pub/Sub) ──► FastAPI (REST + SSE) ──► React dashboard
              │                 │                          ▲
              ├──► MongoDB      └──► commentary agent ─────┘  (LLM + edge-tts → audio clips)
              └──► FalkorDB (knowledge graph) ──► GraphRAG copilot
```

| Layer | Tech |
|---|---|
| Backend | Python 3.12, uv, FastAPI, httpx/asyncio, Pydantic v2 |
| Storage | Redis (hot path, dedup, Pub/Sub), MongoDB (match timeline), FalkorDB (graph) |
| AI | Gemini Flash with a fallback chain (or Ollama), FAISS style/commentary retrieval, edge-tts |
| Frontend | React 19, Vite, Tailwind CSS 4, framer-motion, Recharts, lucide-react |

## Prerequisites

- Docker Desktop
- [uv](https://docs.astral.sh/uv/) (Python is pinned to 3.12 via `.python-version`)
- Node.js 20+
- A Gemini API key (or a local Ollama) for commentary and the copilot

## Setup

```bash
git clone https://github.com/siddsahu17/Barcelona.git
cd Barcelona

cp .env.example .env              # then set GEMINI_API_KEY
uv sync
docker compose up -d              # Redis :6379, MongoDB :27017, FalkorDB :6380 (browser UI :3000)

# Fetch a sample match and load it into MongoDB + the graph
uv run python -m src.collectors.fotmob --match-id 5868175
uv run python -m src.graph.builder --sample

cd frontend && npm install
```

`samples/` is not committed; the two commands above recreate `samples/fotmob_sample.json`.

## Running

Use one terminal per process, from the project root:

```bash
# API (run from the root so the audio folder resolves)
uv run uvicorn src.api.main:app --port 8000

# Commentary agent
uv run python -m src.agents.commentary_agent --match-id 5868175

# Frontend
cd frontend && npm run dev
```

Open http://localhost:5173/?match=5868175, click the speaker icon once (browsers need a click before audio can autoplay), pick a speed and switch on **REPLAY MODE**.

## Testing on a live match

1. Find the match id in the FotMob match URL.
2. Start Docker, the API and the frontend as above.
3. Check parsing before kickoff (writes nothing):
   ```bash
   uv run python -m src.workers.poller --match-id <id> --once --dry-run
   ```
4. Shortly before kickoff, start the poller and the agent, then open `http://localhost:5173/?match=<id>`:
   ```bash
   uv run python -m src.workers.poller --match-id <id>
   uv run python -m src.agents.commentary_agent --match-id <id>
   ```

The poller runs through half-time and stops itself at full time; it is restart-safe (already-seen events are skipped). Leave Replay Mode off while a match is live. After full time the match is stored and can be replayed straight away.

## API

| Method | Path | Description |
|---|---|---|
| GET | `/health` | Redis / MongoDB / FalkorDB status |
| GET | `/matches` | Stored matches, newest first |
| GET | `/matches/{id}/state` | Live score, clock and team stats |
| GET | `/matches/{id}/shots` | Shots with xG and pitch coordinates |
| GET | `/matches/{id}/players` | Ratings, minutes, xG, xA |
| GET | `/matches/{id}/timeline` | Commentary in replay order |
| GET | `/matches/{id}/graph` | Tactical graph (lineup nodes, assist/pass edges) |
| GET | `/matches/{id}/stream` | SSE of match events |
| GET | `/matches/{id}/audio/stream` | SSE of commentary lines with audio URLs |
| POST | `/matches/{id}/replay?speed_s=2.0&fresh=true` | Start a replay |
| POST | `/matches/{id}/replay/stop` | Stop the replay |
| GET | `/matches/{id}/replay` | Replay status |
| POST | `/ask` | `{question, match_id}` → `{answer, cypher_used, sources}` |

## Other commands

```bash
uv run python -m src.workers.poller --help              # live poller options
uv run python -m src.collectors.soccerdata_loader       # historical source check
uv run pytest                                           # backend tests (need Docker + an LLM)
cd frontend && npm run build                            # production build
```

## Known limits

- FotMob's JSON API sits behind a bot challenge, so data is read from the public match page and commentary feed. The project does not try to bypass the challenge.
- No pass feed yet, so the tactical graph shows lineup positions and assist links rather than a full pass network.
- Possession, passes and corners exist only as full-match totals, so they show "—" during a replay.
- No off-ball tracking data is used or simulated.
