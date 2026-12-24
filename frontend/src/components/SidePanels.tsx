import { motion } from 'framer-motion'
import { useMemo } from 'react'
import type { LiveMatchState, PlayerMatchStats, ShotEvent, TeamLiveStats } from '../lib/api'
import { isBarca, teamCode } from '../lib/format'
import { JerseyBadge } from './Brand'

const BLUE = '#3B82F6'
const GARNET = '#E0487A'

export function SquadRatings({ players, shots, teamId, teamName, replay = false }: {
  players: PlayerMatchStats[]
  shots: ShotEvent[]
  teamId: number | null
  teamName: string
  replay?: boolean
}) {
  const rows = useMemo(() => {
    const goals = new Map<number, number>()
    const assists = new Map<number, number>()
    for (const s of shots) {
      if (s.result !== 'Goal') continue
      goals.set(s.player_id, (goals.get(s.player_id) ?? 0) + 1)
      if (s.assist_player_id) assists.set(s.assist_player_id, (assists.get(s.assist_player_id) ?? 0) + 1)
    }
    return players
      .filter((p) => p.team_id === teamId && p.rating !== null)
      .sort((a, b) => (b.rating ?? 0) - (a.rating ?? 0))
      .map((p) => ({ p, g: goals.get(p.player_id) ?? 0, a: assists.get(p.player_id) ?? 0 }))
  }, [players, shots, teamId])

  return (
    <section className="card p-6" aria-labelledby="ratings-title">
      <p className="eyebrow">
        {isBarca(teamName) ? 'Barça' : teamCode(teamName)} · {replay ? 'ratings at FT · G/A live' : 'rated players'}
      </p>
      <h2 id="ratings-title" className="mt-1 mb-4 font-display text-lg font-semibold text-white">Squad Live Ratings</h2>
      <ul className="scroll-thin -mr-2 max-h-[520px] space-y-3.5 overflow-y-auto pr-2">
        {rows.map(({ p, g, a }) => {
          const top = (p.rating ?? 0) >= 8
          const detail = [p.minutes_played ? `${p.minutes_played}'` : null, g ? `${g}G` : null, a ? `${a}A` : null, p.role === 'sub' ? 'SUB' : null]
            .filter(Boolean)
            .join(' · ')
          return (
            <li key={p.player_id} className="flex items-center gap-3">
              <JerseyBadge number={p.shirt_number} barca={isBarca(teamName)} />
              <div className="min-w-0 flex-1">
                <p className="truncate font-display text-[15px] font-semibold text-slate-100">{p.name}</p>
                <p className="num text-[11px] text-slate-500">{detail}</p>
              </div>
              <span
                className={`num rounded-lg px-2 py-0.5 text-sm font-bold ${top ? 'bg-gold text-[#0A0E1A]' : 'bg-slate-800 text-slate-200'}`}
                aria-label={`rating ${p.rating}`}
              >
                {p.rating?.toFixed(1)}
              </span>
            </li>
          )
        })}
        {rows.length === 0 && <li className="text-sm text-slate-500">Ratings appear once FotMob publishes them.</li>}
      </ul>
    </section>
  )
}

type StatKey = keyof Pick<TeamLiveStats, 'possession' | 'shots' | 'passes' | 'pass_accuracy' | 'shots_on_target' | 'corners'>
const STATS: { key: StatKey; label: string; pct?: boolean; fullMatchOnly?: boolean }[] = [
  { key: 'possession', label: 'Possession', pct: true, fullMatchOnly: true },
  { key: 'shots', label: 'Shots' },
  { key: 'passes', label: 'Passes', fullMatchOnly: true },
  { key: 'pass_accuracy', label: 'Pass Accuracy', pct: true, fullMatchOnly: true },
  { key: 'shots_on_target', label: 'Shots on Target' },
  { key: 'corners', label: 'Corners', fullMatchOnly: true },
]

export function Telemetry({ state, replay }: { state: LiveMatchState | null; replay: boolean }) {
  if (!state) return <section className="card h-80 animate-pulse" />
  const h = state.home
  const a = state.away
  return (
    <section className="card p-6" aria-labelledby="telemetry-title">
      <p className="eyebrow">{teamCode(h.name)} vs {teamCode(a.name)}</p>
      <h2 id="telemetry-title" className="mt-1 mb-5 font-display text-lg font-semibold text-white">Match Telemetry</h2>
      <dl className="space-y-4">
        {STATS.map(({ key, label, pct, fullMatchOnly }) => {
          const hv = h[key]
          const av = a[key]
          const missing = hv === null || av === null
          const total = (hv ?? 0) + (av ?? 0)
          const share = missing || total === 0 ? 50 : ((hv ?? 0) / total) * 100
          const fmt = (v: number | null) => (v === null ? '—' : `${v}${pct ? '%' : ''}`)
          return (
            <div key={key}>
              <div className="flex items-baseline justify-between text-sm">
                <span className="num font-bold text-slate-100">{fmt(hv)}</span>
                <dt className="text-[13px] text-slate-400">
                  {label}
                  {missing && fullMatchOnly && replay && <span className="num ml-1 text-[10px] text-slate-600">· at FT</span>}
                </dt>
                <span className="num font-bold text-slate-100">{fmt(av)}</span>
              </div>
              <dd className="mt-1.5 flex h-[5px] gap-[2px] overflow-hidden rounded-full bg-line">
                {!missing && (
                  <>
                    <motion.span className="h-full rounded-l-full" style={{ background: BLUE }} animate={{ width: `${share}%` }} />
                    <motion.span className="h-full flex-1 rounded-r-full" style={{ background: GARNET }} />
                  </>
                )}
              </dd>
            </div>
          )
        })}
      </dl>
      {replay && (
        <p className="num mt-4 text-[11px] leading-relaxed text-slate-500">
          Replay shows only stats the events prove so far. Possession, passes and corners exist only as full-match totals.
        </p>
      )}
    </section>
  )
}
