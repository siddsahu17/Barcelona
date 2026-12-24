import { AnimatePresence, motion } from 'framer-motion'
import { useCallback, useEffect, useState } from 'react'
import { CommentaryFeed } from './components/CommentaryFeed'
import { Copilot } from './components/Copilot'
import { DruryRadio } from './components/DruryRadio'
import { ShotMap } from './components/ShotMap'
import { SquadRatings, Telemetry } from './components/SidePanels'
import { TacticalGraph } from './components/TacticalGraph'
import { TopBar, type Tab } from './components/TopBar'
import { XgMomentum } from './components/XgMomentum'
import { api, type MatchInfo } from './lib/api'
import { isBarca, parseMinute } from './lib/format'
import { useDrury } from './lib/useDrury'
import { useMatch } from './lib/useMatch'

const DEFAULT_MATCH_ID = 5868175

function initialMatchId(): number {
  const q = Number(new URLSearchParams(window.location.search).get('match'))
  return Number.isInteger(q) && q > 0 ? q : DEFAULT_MATCH_ID
}

export default function App() {
  const [matchId, setMatchId] = useState(initialMatchId)
  const [matches, setMatches] = useState<MatchInfo[]>([])
  const [tab, setTab] = useState<Tab>('live')
  const [speed, setSpeed] = useState(2)
  const match = useMatch(matchId, matches)
  const radio = useDrury(matchId)

  useEffect(() => {
    api.matches().then(setMatches).catch(() => setMatches([]))
  }, [])

  const changeMatch = useCallback((id: number) => {
    setMatchId(id)
    const url = new URL(window.location.href)
    url.searchParams.set('match', String(id))
    window.history.replaceState(null, '', url)
  }, [])

  const { state, info } = match
  const home = state?.home
  const away = state?.away
  // Focus team: Barça when playing, otherwise the home side
  const focus = home && away ? (isBarca(away.name) && !isBarca(home.name) ? away : home) : null
  const opp = focus && home && away ? (focus === home ? away : home) : null
  const liveMinute = parseMinute(state?.minute).minute

  const crumbs = [
    info?.league ?? state?.league,
    info?.round ? `Round ${info.round}` : null,
    info ? new Date(info.kickoff_utc).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' }) : null,
    info?.home.manager_name && info.away.manager_name ? `${info.home.manager_name} vs ${info.away.manager_name}` : null,
  ].filter(Boolean)

  return (
    <div className="min-h-screen bg-canvas">
      <TopBar
        state={state}
        matches={matches}
        matchId={matchId}
        onMatchChange={changeMatch}
        replayActive={match.replayActive}
        replayBusy={match.replayBusy}
        speed={speed}
        onSpeedChange={setSpeed}
        onReplayToggle={() => void (match.replayActive ? match.stopReplay() : match.startReplay(speed))}
        tab={tab}
        onTabChange={setTab}
      />

      <main className="mx-auto max-w-[1880px] px-6 pt-6 pb-28 lg:px-8">
        <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
          <p className="eyebrow">{crumbs.join(' · ') || 'Loading match…'}</p>
          <div className="num flex items-center gap-3 text-[11px] text-slate-500">
            {match.replayActive && match.replay && (
              <span className="text-gold">
                replay {match.replay.published}/{match.replay.total} events · {match.replay.speed_s}s per minute
              </span>
            )}
            <span className="inline-flex items-center gap-1.5">
              <span className={`h-1.5 w-1.5 rounded-full ${match.streamOpen ? 'bg-emerald-400' : 'bg-slate-600'}`} />
              event stream {match.streamOpen ? 'connected' : 'reconnecting'}
            </span>
          </div>
        </div>

        {match.error && (
          <div role="alert" className="mb-5 rounded-2xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-200">
            Backend error: {match.error}. Is the API running at the configured VITE_API_URL?
          </div>
        )}

        <AnimatePresence mode="wait">
          {tab === 'live' ? (
            <motion.div
              key="live"
              initial={{ opacity: 0, y: 8 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              className="grid gap-6 lg:grid-cols-2 xl:grid-cols-[55fr_25fr_20fr]"
            >
              <div className="space-y-6 lg:col-span-2 xl:col-span-1">
                <ShotMap shots={match.shots} focusTeamId={focus?.team_id ?? null} focusName={focus?.name ?? ''} oppName={opp?.name ?? ''} />
                <XgMomentum shots={match.shots} focusTeamId={focus?.team_id ?? null} focusName={focus?.name ?? ''} oppName={opp?.name ?? ''} liveMinute={liveMinute} inProgress={match.replayActive || (!!state && state.started && !state.finished)} />
              </div>
              <div className="flex min-h-0 flex-col gap-6">
                <DruryRadio radio={radio} />
                <CommentaryFeed commentary={match.commentary} drury={radio.lines} />
              </div>
              <div className="space-y-6">
                <SquadRatings players={match.players} shots={match.shots} teamId={focus?.team_id ?? null} teamName={focus?.name ?? ''} replay={match.replayActive} />
                <Telemetry state={state} replay={match.replayActive} />
              </div>
            </motion.div>
          ) : (
            <motion.div key="graph" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -8 }}>
              <TacticalGraph matchId={matchId} />
            </motion.div>
          )}
        </AnimatePresence>

        <footer className="num mt-10 text-center text-[11px] text-slate-600">
          Culer Nation is an unofficial fan project · not affiliated with FC Barcelona · data via FotMob
        </footer>
      </main>

      {tab === 'graph' && <Copilot matchId={matchId} />}
    </div>
  )
}
