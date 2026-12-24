import { useCallback, useEffect, useRef, useState } from 'react'
import {
  api,
  ApiError,
  subscribe,
  type CommentaryEntry,
  type LiveMatchState,
  type MatchInfo,
  type PlayerMatchStats,
  type ReplayStatus,
  type ShotEvent,
} from './api'

export interface MatchData {
  info: MatchInfo | null
  state: LiveMatchState | null
  shots: ShotEvent[]
  players: PlayerMatchStats[]
  commentary: CommentaryEntry[]
  error: string | null
  streamOpen: boolean
  replay: ReplayStatus | null
  replayActive: boolean
  replayBusy: boolean
  startReplay: (speedS: number) => Promise<void>
  stopReplay: () => Promise<void>
}

const upsert = <T extends { event_id: string }>(list: T[], item: T) =>
  list.some((x) => x.event_id === item.event_id) ? list : [...list, item]

export function useMatch(matchId: number, matches: MatchInfo[]): MatchData {
  const [state, setState] = useState<LiveMatchState | null>(null)
  const [shots, setShots] = useState<ShotEvent[]>([])
  const [players, setPlayers] = useState<PlayerMatchStats[]>([])
  const [commentary, setCommentary] = useState<CommentaryEntry[]>([])
  const [error, setError] = useState<string | null>(null)
  const [streamOpen, setStreamOpen] = useState(false)
  const [replay, setReplay] = useState<ReplayStatus | null>(null)
  const [replayBusy, setReplayBusy] = useState(false)
  const stateTimer = useRef<number | undefined>(undefined)

  const replayActive = replay?.state === 'running'
  const info = matches.find((m) => m.match_id === matchId) ?? null

  const refreshState = useCallback(() => {
    window.clearTimeout(stateTimer.current)
    stateTimer.current = window.setTimeout(() => {
      api.state(matchId).then(setState).catch(() => undefined)
    }, 250)
  }, [matchId])

  const hydrate = useCallback(async () => {
    try {
      const [st, sh, pl, tl] = await Promise.all([
        api.state(matchId),
        api.shots(matchId),
        api.players(matchId),
        api.timeline(matchId).catch((e: unknown) => (e instanceof ApiError && e.status === 404 ? [] : Promise.reject(e))),
      ])
      setState(st)
      setShots(sh)
      setPlayers(pl)
      setCommentary(tl)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [matchId])

  // Initial load + resume an already-running replay
  useEffect(() => {
    void hydrate()
    api
      .replayStatus(matchId)
      .then((r) => {
        setReplay(r)
        if (r.state === 'running') {
          setShots([])
          setCommentary([])
        }
      })
      .catch(() => setReplay(null))
  }, [hydrate, matchId])

  // Live events: append shots / commentary, refresh the scoreboard
  useEffect(
    () =>
      subscribe(
        `/matches/${matchId}/stream`,
        {
          ShotEvent: (d) => {
            setShots((s) => upsert(s, d as ShotEvent))
            refreshState()
          },
          CommentaryEntry: (d) => {
            setCommentary((c) => upsert(c, d as CommentaryEntry))
            refreshState()
          },
        },
        setStreamOpen,
      ),
    [matchId, refreshState],
  )

  // While a replay runs, poll its status; when it ends, re-hydrate the full match
  useEffect(() => {
    if (!replayActive) return
    const t = window.setInterval(async () => {
      try {
        const r = await api.replayStatus(matchId)
        setReplay(r)
        if (r.state !== 'running') void hydrate()
      } catch {
        /* transient: next tick retries */
      }
    }, 2000)
    return () => window.clearInterval(t)
  }, [replayActive, matchId, hydrate])

  const startReplay = useCallback(
    async (speedS: number) => {
      setReplayBusy(true)
      try {
        setShots([])
        setCommentary([])
        const r = await api.startReplay(matchId, speedS)
        setReplay(r)
        refreshState()
      } catch (e) {
        if (e instanceof ApiError && e.status === 409) setReplay(await api.replayStatus(matchId))
        else {
          setError(e instanceof Error ? e.message : String(e))
          void hydrate()
        }
      } finally {
        setReplayBusy(false)
      }
    },
    [matchId, refreshState, hydrate],
  )

  const stopReplay = useCallback(async () => {
    setReplayBusy(true)
    try {
      setReplay(await api.stopReplay(matchId))
    } catch (e) {
      if (!(e instanceof ApiError && e.status === 404)) setError(e instanceof Error ? e.message : String(e))
      setReplay((r) => (r ? { ...r, state: 'stopped' } : r))
    } finally {
      setReplayBusy(false)
      void hydrate()
    }
  }, [matchId, hydrate])

  return {
    info, state, shots, players, commentary, error, streamOpen,
    replay, replayActive, replayBusy, startReplay, stopReplay,
  }
}
