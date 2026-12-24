import { motion } from 'framer-motion'
import { Activity, Loader2, Network } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api, type Health, type LiveMatchState, type MatchInfo } from '../lib/api'
import { parseMinute, teamCode } from '../lib/format'
import { HexMark, TeamPill } from './Brand'

export type Tab = 'live' | 'graph'
export const SPEEDS = [0.5, 1, 2] as const

interface Props {
  state: LiveMatchState | null
  matches: MatchInfo[]
  matchId: number
  onMatchChange: (id: number) => void
  replayActive: boolean
  replayBusy: boolean
  speed: number
  onSpeedChange: (s: number) => void
  onReplayToggle: () => void
  tab: Tab
  onTabChange: (t: Tab) => void
}

function StatusPill({ state, replay }: { state: LiveMatchState | null; replay: boolean }) {
  const live = !!state && state.started && !state.finished
  const [label, color] = replay ? ['REPLAY', '#EDBB00'] : live ? ['LIVE', '#ef4444'] : state?.finished ? ['FULL TIME', '#64748b'] : ['PRE-MATCH', '#64748b']
  const pulsing = replay || live
  return (
    <span
      className="num inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-bold tracking-[0.18em]"
      style={{ color, borderColor: `${color}66`, background: `${color}14` }}
    >
      <span className="relative flex h-1.5 w-1.5">
        {pulsing && <span className="absolute inline-flex h-full w-full animate-ping rounded-full opacity-75" style={{ background: color }} />}
        <span className="relative inline-flex h-1.5 w-1.5 rounded-full" style={{ background: color }} />
      </span>
      {label}
    </span>
  )
}

function MiniScoreboard({ state, replay }: { state: LiveMatchState | null; replay: boolean }) {
  if (!state) {
    return <div className="card h-[62px] w-[380px] animate-pulse !rounded-2xl" />
  }
  const { minute, added } = parseMinute(state.minute)
  const pct = state.finished && !replay ? 100 : Math.min(100, ((minute + added * 0.1) / 90) * 100)
  const statusText = replay ? 'REPLAY' : state.finished ? state.status : state.started ? 'LIVE' : state.status
  return (
    <div className="card relative flex items-center gap-4 !rounded-2xl px-5 py-3 shadow-[0_8px_32px_rgba(0,0,0,.45)]">
      <TeamPill code={teamCode(state.home.name)} name={state.home.name} />
      <span className="font-display text-2xl font-bold text-white num" aria-label={`${state.home.score} to ${state.away.score}`}>
        {state.home.score} — {state.away.score}
      </span>
      <TeamPill code={teamCode(state.away.name)} name={state.away.name} />
      <span className="h-6 w-px bg-line" />
      <span className="num text-sm font-bold text-gold">
        {statusText} {state.minute ? `${state.minute}'` : ''}
      </span>
      <div className="absolute inset-x-5 bottom-1.5 h-[3px] overflow-hidden rounded-full bg-line" aria-hidden="true">
        <motion.div
          className="h-full rounded-full"
          style={{ background: 'linear-gradient(90deg,#004D98,#A50044,#EDBB00)' }}
          animate={{ width: `${pct}%` }}
          transition={{ duration: 0.6 }}
        />
      </div>
    </div>
  )
}

function HealthDot() {
  const [health, setHealth] = useState<Health | null>(null)
  const [down, setDown] = useState(false)
  useEffect(() => {
    const check = () =>
      api
        .health()
        .then((h) => {
          setHealth(h)
          setDown(false)
        })
        .catch(() => setDown(true))
    check()
    const t = window.setInterval(check, 15000)
    return () => window.clearInterval(t)
  }, [])
  const color = down ? '#ef4444' : health?.status === 'ok' ? '#22c55e' : health ? '#f59e0b' : '#64748b'
  const label = down ? 'Backend offline' : health ? `FalkorDB + Redis ${health.status === 'ok' ? 'online' : 'degraded'}` : 'Checking…'
  const title = health ? `redis: ${health.redis} · mongo: ${health.mongo} · falkordb: ${health.falkordb}` : label
  return (
    <span className="num hidden items-center gap-2 text-[11px] text-slate-400 xl:inline-flex" title={title}>
      <span className="h-2.5 w-2.5 rounded-full" style={{ background: color, boxShadow: `0 0 8px ${color}` }} />
      {label}
    </span>
  )
}

export function TopBar(p: Props) {
  return (
    <header className="sticky top-0 z-30 border-b border-line bg-canvas/90 backdrop-blur">
      <div className="senyera" />
      <div className="mx-auto flex max-w-[1880px] flex-wrap items-center justify-between gap-4 px-6 py-3 lg:px-8">
        <div className="flex items-center gap-4">
          <HexMark size={34} />
          <span className="font-display text-xl font-bold tracking-[0.12em] text-white">
            CULER <span className="text-gold">NATION</span>
          </span>
          <StatusPill state={p.state} replay={p.replayActive} />
          <div className="flex items-center gap-2">
            <button
              role="switch"
              aria-checked={p.replayActive}
              aria-label="Replay mode"
              disabled={p.replayBusy}
              onClick={p.onReplayToggle}
              className={`relative h-6 w-11 rounded-full border transition-colors disabled:opacity-60 ${
                p.replayActive ? 'border-gold/60 bg-gold/25' : 'border-line bg-slate-800'
              }`}
            >
              <motion.span
                className="absolute top-0.5 left-0.5 flex h-[18px] w-[18px] items-center justify-center rounded-full"
                style={{ background: p.replayActive ? '#EDBB00' : '#64748b' }}
                animate={{ x: p.replayActive ? 20 : 0 }}
                transition={{ type: 'spring', stiffness: 500, damping: 32 }}
              >
                {p.replayBusy && <Loader2 className="h-3 w-3 animate-spin text-canvas" />}
              </motion.span>
            </button>
            <span className="num text-[11px] tracking-[0.2em] text-slate-400">REPLAY MODE</span>
            <div className="flex overflow-hidden rounded-md border border-line" role="radiogroup" aria-label="Replay speed (seconds per match minute)">
              {SPEEDS.map((s) => (
                <button
                  key={s}
                  role="radio"
                  aria-checked={p.speed === s}
                  disabled={p.replayActive}
                  onClick={() => p.onSpeedChange(s)}
                  title={p.replayActive ? 'Stop the replay to change speed' : `${s}s per match minute`}
                  className={`num px-1.5 py-0.5 text-[10px] transition-colors disabled:cursor-not-allowed ${
                    p.speed === s ? 'bg-gold/20 text-gold' : 'text-slate-500 hover:text-slate-300'
                  }`}
                >
                  {s}s
                </button>
              ))}
            </div>
          </div>
        </div>

        <MiniScoreboard state={p.state} replay={p.replayActive} />

        <div className="flex items-center gap-4">
          {p.matches.length > 1 && (
            <select
              value={p.matchId}
              onChange={(e) => p.onMatchChange(Number(e.target.value))}
              className="num rounded-lg border border-line bg-card px-2 py-1.5 text-xs text-slate-300"
              aria-label="Match"
            >
              {p.matches.map((m) => (
                <option key={m.match_id} value={m.match_id}>
                  {teamCode(m.home.name)} {m.home.score}-{m.away.score} {teamCode(m.away.name)} · {m.kickoff_utc.slice(0, 10)}
                </option>
              ))}
            </select>
          )}
          <nav className="flex rounded-full border border-line bg-card p-1" aria-label="Views">
            {([
              ['live', 'Matchday Live', Activity],
              ['graph', 'Tactical Graph', Network],
            ] as const).map(([key, label, Icon]) => (
              <button
                key={key}
                onClick={() => p.onTabChange(key)}
                aria-current={p.tab === key}
                className={`relative flex items-center gap-2 rounded-full px-4 py-1.5 font-display text-sm font-semibold transition-colors ${
                  p.tab === key ? 'text-white' : 'text-slate-400 hover:text-slate-200'
                }`}
              >
                {p.tab === key && (
                  <motion.span layoutId="tab-pill" className="absolute inset-0 rounded-full bg-blau" transition={{ type: 'spring', stiffness: 400, damping: 34 }} />
                )}
                <Icon className="relative h-4 w-4" />
                <span className="relative">{label}</span>
              </button>
            ))}
          </nav>
          <HealthDot />
        </div>
      </div>
    </header>
  )
}
