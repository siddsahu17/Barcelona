import { useMemo } from 'react'
import { Area, AreaChart, CartesianGrid, ReferenceDot, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { ShotEvent } from '../lib/api'
import { clockOf, minuteLabel, teamCode } from '../lib/format'

const BLUE = '#3B82F6'
const GARNET = '#E0487A'
const GOLD = '#EDBB00'

interface Point {
  t: number
  focus: number
  opp: number
}

interface Props {
  shots: ShotEvent[]
  focusTeamId: number | null
  focusName: string
  oppName: string
  liveMinute: number
  /** During a replay the series stops at the current minute instead of running on to 90'. */
  inProgress?: boolean
}

export function XgMomentum({ shots, focusTeamId, focusName, oppName, liveMinute, inProgress = false }: Props) {
  const { data, goals, end, totals } = useMemo(() => {
    const ordered = [...shots].sort((a, b) => clockOf(a.minute, a.minute_added) - clockOf(b.minute, b.minute_added))
    const lastShot = ordered.length ? clockOf(ordered[ordered.length - 1].minute, ordered[ordered.length - 1].minute_added) : 0
    const end = Math.max(liveMinute, lastShot, 90)
    let focus = 0
    let opp = 0
    const pts: Point[] = [{ t: 0, focus: 0, opp: 0 }]
    const goals: { t: number; y: number; label: string; focus: boolean; who: string }[] = []
    for (const s of ordered) {
      const t = clockOf(s.minute, s.minute_added)
      const mine = s.team_id === focusTeamId
      if (mine) focus += s.expected_goals ?? 0
      else opp += s.expected_goals ?? 0
      pts.push({ t, focus: +focus.toFixed(3), opp: +opp.toFixed(3) })
      if (s.result === 'Goal') {
        goals.push({ t, y: mine ? focus : opp, label: minuteLabel(s.minute, s.minute_added), focus: mine, who: s.player_name })
      }
    }
    const stop = inProgress ? Math.max(liveMinute, lastShot) : end
    pts.push({ t: stop, focus: +focus.toFixed(3), opp: +opp.toFixed(3) })
    return { data: pts, goals, end, totals: { focus, opp } }
  }, [shots, focusTeamId, liveMinute, inProgress])

  const valueAt = (t: number) => [...data].reverse().find((p) => p.t <= t) ?? data[0]
  const fc = teamCode(focusName)
  const oc = teamCode(oppName)

  return (
    <section className="card p-6" aria-labelledby="xg-title">
      <div className="mb-2 flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="eyebrow">Cumulative expected goals</p>
          <h2 id="xg-title" className="mt-1 font-display text-lg font-semibold text-white">xG Momentum Over Time</h2>
        </div>
        <div className="num flex items-center gap-4 text-sm text-slate-200" aria-label="Legend">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full" style={{ background: BLUE }} /> {fc} <b className="text-white">{totals.focus.toFixed(2)}</b>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full" style={{ background: GARNET }} /> {oc} <b className="text-white">{totals.opp.toFixed(2)}</b>
          </span>
        </div>
      </div>

      <div className="h-[260px]" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={data} margin={{ top: 22, right: 12, bottom: 0, left: -18 }}>
            <defs>
              <linearGradient id="xg-focus" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={BLUE} stopOpacity={0.4} />
                <stop offset="100%" stopColor={BLUE} stopOpacity={0.04} />
              </linearGradient>
              <linearGradient id="xg-opp" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor={GARNET} stopOpacity={0.35} />
                <stop offset="100%" stopColor={GARNET} stopOpacity={0.04} />
              </linearGradient>
            </defs>
            <CartesianGrid stroke="#1E293B" strokeDasharray="2 4" vertical={false} />
            <XAxis
              dataKey="t"
              type="number"
              domain={[0, end]}
              ticks={[0, 15, 30, 45, 60, 75, 90]}
              tickFormatter={(v: number) => `${v}'`}
              tick={{ fill: '#64748b', fontSize: 11, fontFamily: 'JetBrains Mono' }}
              axisLine={{ stroke: '#1E293B' }}
              tickLine={false}
            />
            <YAxis
              allowDecimals={false}
              tick={{ fill: '#64748b', fontSize: 11, fontFamily: 'JetBrains Mono' }}
              axisLine={false}
              tickLine={false}
            />
            <ReferenceLine x={45.95} stroke="#475569" strokeDasharray="3 3" label={{ value: 'HT', position: 'top', fill: '#64748b', fontSize: 11 }} />
            <Area type="stepAfter" dataKey="opp" stroke={GARNET} strokeWidth={2} fill="url(#xg-opp)" isAnimationActive={false} />
            <Area type="stepAfter" dataKey="focus" stroke={BLUE} strokeWidth={2} fill="url(#xg-focus)" isAnimationActive={false} />
            {goals.map((g) => (
              <ReferenceDot
                key={`${g.t}-${g.who}`}
                x={g.t}
                y={g.y}
                r={5}
                fill={GOLD}
                stroke="#131A2E"
                strokeWidth={2}
                label={{ value: `${g.label}'`, position: 'top', fill: GOLD, fontSize: 11, fontFamily: 'JetBrains Mono' }}
              />
            ))}
            <Tooltip
              cursor={{ stroke: '#64748b', strokeDasharray: '3 3' }}
              content={({ active, label }) => {
                if (!active || label === undefined) return null
                const t = Number(label)
                const p = valueAt(t)
                const g = goals.find((x) => Math.abs(x.t - t) < 0.01)
                return (
                  <div className="rounded-xl border border-line bg-[#0A0E1A]/95 px-3 py-2 text-xs shadow-xl">
                    <p className="num text-slate-400">{Math.floor(t)}'</p>
                    <p className="num text-slate-100">{fc} {p.focus.toFixed(2)} xG</p>
                    <p className="num text-slate-100">{oc} {p.opp.toFixed(2)} xG</p>
                    {g && <p className="num mt-1 text-gold">⚽ {g.who}</p>}
                  </div>
                )
              }}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>

      <table className="sr-only">
        <caption>Goals and cumulative xG at the moment of each goal</caption>
        <thead>
          <tr><th>Minute</th><th>Scorer</th><th>{fc} xG</th><th>{oc} xG</th></tr>
        </thead>
        <tbody>
          {goals.map((g) => {
            const p = valueAt(g.t)
            return (
              <tr key={`${g.t}-${g.who}`}><td>{g.label}</td><td>{g.who}</td><td>{p.focus.toFixed(2)}</td><td>{p.opp.toFixed(2)}</td></tr>
            )
          })}
        </tbody>
      </table>
    </section>
  )
}
