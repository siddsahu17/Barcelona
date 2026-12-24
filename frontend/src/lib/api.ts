// Typed client for the Culer Nation FastAPI backend. Types mirror src/schemas/models.py.

export const API_BASE: string = (import.meta.env.VITE_API_URL as string | undefined) ?? 'http://localhost:8000'

export interface TeamLiveStats {
  team_id: number
  name: string
  score: number
  possession: number | null
  xg: number | null
  shots: number | null
  shots_on_target: number | null
  passes: number | null
  accurate_passes: number | null
  pass_accuracy: number | null
  corners: number | null
}

export interface LiveMatchState {
  match_id: number
  league: string
  kickoff_utc: string
  status: string
  started: boolean
  finished: boolean
  minute: string | null
  home: TeamLiveStats
  away: TeamLiveStats
}

export interface TeamSheet {
  team_id: number
  name: string
  side: 'home' | 'away'
  score: number
  formation: string | null
  manager_id: number | null
  manager_name: string | null
}

export interface MatchInfo {
  match_id: number
  name: string
  league_id: number
  league: string
  round: string | null
  kickoff_utc: string
  finished: boolean
  home: TeamSheet
  away: TeamSheet
}

export interface ShotEvent {
  event_id: string
  match_id: number
  shot_id: number
  team_id: number
  player_id: number
  player_name: string
  minute: number
  minute_added: number | null
  period: string
  x: number
  y: number
  expected_goals: number | null
  expected_goals_on_target: number | null
  result: string
  situation: string
  shot_type: string | null
  is_on_target: boolean
  is_blocked: boolean
  is_own_goal: boolean
  assist_player_id: number | null
  assist_player_name: string | null
}

export interface PlayerMatchStats {
  match_id: number
  player_id: number
  name: string
  shirt_number: string | null
  rating: number | null
  team_id: number
  team_name: string
  role: 'starter' | 'sub'
  minutes_played: number | null
  expected_goals: number | null
  expected_assists: number | null
  layout_x: number | null
  layout_y: number | null
}

export interface CommentaryEntry {
  event_id: string
  match_id: number
  message_id: string
  minute: number
  minute_added: number | null
  event_type: string
  text: string
  is_highlight: boolean
}

export interface DruryLine {
  event_id: string
  match_id: number
  minute: string
  raw_text: string
  drury_text: string
  audio_path: string
  audio_url?: string
}

export interface ReplayStatus {
  match_id: number
  speed_s: number
  total: number
  state: 'running' | 'finished' | 'stopped' | 'failed'
  published: number
  minute: string | null
  error: string | null
}

export interface Health {
  status: 'ok' | 'degraded'
  redis: string
  mongo: string
  falkordb: string
}

export interface GraphNode {
  player_id: number
  name: string
  shirt_number: string | null
  role: 'starter' | 'sub'
  rating: number | null
  minutes: number | null
  xG: number | null
  xA: number | null
  layout_x: number | null
  layout_y: number | null
  shots: number
  goals: number
  assists: number
}

export interface GraphEdge {
  source: number
  target: number
  type: 'pass' | 'assist'
  weight: number
  minute?: string
}

export interface TacticalGraph {
  match_id: number
  team_id: number
  team_name: string
  formation: string | null
  nodes: GraphNode[]
  edges: GraphEdge[]
  pass_network_available: boolean
  teams: { team_id: number; name: string; side: 'home' | 'away' }[]
}

export interface AskResponse {
  answer: string
  cypher_used: string | null
  sources: string[]
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init)
  if (!res.ok) {
    let detail = res.statusText
    try {
      const body = (await res.json()) as { detail?: unknown }
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body)
    } catch {
      /* non-JSON error body: keep statusText */
    }
    throw new ApiError(res.status, detail)
  }
  return (await res.json()) as T
}

export const api = {
  health: () => request<Health>('/health'),
  matches: () => request<MatchInfo[]>('/matches'),
  state: (id: number) => request<LiveMatchState>(`/matches/${id}/state`),
  shots: (id: number) => request<ShotEvent[]>(`/matches/${id}/shots`),
  players: (id: number) => request<PlayerMatchStats[]>(`/matches/${id}/players`),
  timeline: (id: number) => request<CommentaryEntry[]>(`/matches/${id}/timeline`),
  graph: (id: number, teamId?: number) =>
    request<TacticalGraph>(`/matches/${id}/graph${teamId ? `?team_id=${teamId}` : ''}`),
  replayStatus: (id: number) => request<ReplayStatus>(`/matches/${id}/replay`),
  startReplay: (id: number, speedS: number) =>
    request<ReplayStatus>(`/matches/${id}/replay?speed_s=${speedS}&fresh=true`, { method: 'POST' }),
  stopReplay: (id: number) => request<ReplayStatus>(`/matches/${id}/replay/stop`, { method: 'POST' }),
  ask: (question: string, matchId: number, signal?: AbortSignal) =>
    request<AskResponse>('/ask', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, match_id: String(matchId) }),
      signal,
    }),
}

export const audioSrc = (line: DruryLine): string | null =>
  line.audio_url ? `${API_BASE}${line.audio_url}` : null

/** Subscribe to named SSE events; returns an unsubscribe function. EventSource reconnects on its own. */
export function subscribe(
  path: string,
  handlers: Record<string, (data: unknown) => void>,
  onStatus?: (open: boolean) => void,
): () => void {
  const es = new EventSource(`${API_BASE}${path}`)
  es.onopen = () => onStatus?.(true)
  es.onerror = () => onStatus?.(false)
  for (const [event, fn] of Object.entries(handlers)) {
    es.addEventListener(event, (e) => fn(JSON.parse((e as MessageEvent<string>).data)))
  }
  return () => es.close()
}
