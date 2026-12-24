import { AnimatePresence, motion } from 'framer-motion'
import { useMemo, useRef, useState, type MouseEvent, type ReactNode } from 'react'
import type { ShotEvent } from '../lib/api'
import { fmtXg, minuteLabel, teamCode } from '../lib/format'
import { PITCH_H, PITCH_W, PitchSvg } from './Pitch'

type Filter = 'all' | 'focus' | 'opp' | 'goals'

const GOLD = '#EDBB00'
const BLUE = '#3B82F6' // lifted Blaugrana for marks on dark (validated)
const GARNET = '#E0487A' // lifted garnet for marks on dark (validated)

interface Props {
  shots: ShotEvent[]
  focusTeamId: number | null
  focusName: string
  oppName: string
}

interface Tip {
  shot: ShotEvent
  left: number
  top: number
}

const radius = (xg: number | null) => 1.1 + Math.sqrt(xg ?? 0) * 3.1

export function ShotMap({ shots, focusTeamId, focusName, oppName }: Props) {
  const [filter, setFilter] = useState<Filter>('all')
  const [tip, setTip] = useState<Tip | null>(null)
  const box = useRef<HTMLDivElement>(null)

  const isFocus = (s: ShotEvent) => s.team_id === focusTeamId
  const visible = useMemo(
    () =>
      shots
        .filter((s) => {
          const focus = s.team_id === focusTeamId
          return filter === 'all' ? true : filter === 'focus' ? focus : filter === 'opp' ? !focus : s.result === 'Goal'
        })
        .sort((a, b) => (b.expected_goals ?? 0) - (a.expected_goals ?? 0)), // small marks drawn on top
    [shots, filter, focusTeamId],
  )
  const totals = useMemo(() => {
    const sum = (focus: boolean) =>
      shots.filter((s) => (s.team_id === focusTeamId) === focus).reduce((a, s) => a + (s.expected_goals ?? 0), 0)
    return { focus: sum(true), opp: sum(false) }
  }, [shots, focusTeamId])

  const showTip = (shot: ShotEvent, e: MouseEvent) => {
    const r = box.current?.getBoundingClientRect()
    if (r) setTip({ shot, left: e.clientX - r.left, top: e.clientY - r.top })
  }

  const filters: [Filter, string][] = [
    ['all', 'ALL'],
    ['focus', /barcelona/i.test(focusName) ? 'BARÇA' : teamCode(focusName)],
    ['opp', oppName.toUpperCase()],
    ['goals', 'GOALS'],
  ]

  return (
    <section className="card p-6" aria-labelledby="shotmap-title">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="eyebrow">Shot map · sized by xG</p>
          <h2 id="shotmap-title" className="mt-1 font-display text-lg font-semibold text-white">Interactive Shot Map</h2>
        </div>
        <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Shot filter">
          {filters.map(([key, label]) => (
            <button
              key={key}
              role="radio"
              aria-checked={filter === key}
              onClick={() => setFilter(key)}
              className={`num rounded-full border px-3 py-1 text-[11px] tracking-[0.12em] transition-colors ${
                filter === key ? 'border-gold/70 bg-gold/15 text-gold' : 'border-line text-slate-400 hover:text-slate-200'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      <div ref={box} className="relative overflow-hidden rounded-2xl border border-line bg-[#0c1325] p-3" onMouseLeave={() => setTip(null)}>
        <PitchSvg label={`Shot map: ${shots.length} shots`} extraHeight={1.5}>
          <defs>
            <filter id="goal-glow" x="-100%" y="-100%" width="300%" height="300%">
              <feGaussianBlur stdDeviation="1.4" result="b" />
              <feMerge>
                <feMergeNode in="b" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>
          <AnimatePresence>
            {visible.map((s) => {
              const focus = isFocus(s)
              // Each team's shots come in its own attacking frame; the opponent attacks right-to-left here.
              const cx = focus ? s.x : PITCH_W - s.x
              const cy = focus ? s.y : PITCH_H - s.y
              const r = radius(s.expected_goals)
              const goal = s.result === 'Goal'
              const color = goal ? GOLD : focus ? BLUE : GARNET
              const filled = goal || s.is_on_target
              return (
                <motion.g
                  key={s.event_id}
                  initial={{ opacity: 0, scale: 0.4 }}
                  animate={{ opacity: 1, scale: 1 }}
                  exit={{ opacity: 0 }}
                  style={{ transformOrigin: `${cx}px ${cy}px`, transformBox: 'view-box' }}
                  transition={{ duration: 0.35 }}
                >
                  <circle
                    cx={cx}
                    cy={cy}
                    r={r}
                    fill={filled ? color : 'transparent'}
                    fillOpacity={goal ? 0.95 : focus ? 0.85 : 0.55}
                    stroke={filled ? '#0A0E1A' : color}
                    strokeWidth={filled ? 0.35 : 0.45}
                    filter={goal ? 'url(#goal-glow)' : undefined}
                  />
                  <circle
                    cx={cx}
                    cy={cy}
                    r={r + 1.6}
                    fill="transparent"
                    className="cursor-pointer"
                    onMouseEnter={(e) => showTip(s, e)}
                    onMouseMove={(e) => showTip(s, e)}
                    tabIndex={0}
                    aria-label={`${s.player_name}, ${minuteLabel(s.minute, s.minute_added)} minute, ${s.result}, xG ${fmtXg(s.expected_goals)}`}
                  />
                </motion.g>
              )
            })}
          </AnimatePresence>
          <text x={0} y={PITCH_H + 2.6} className="num" fontSize={1.7} fill="#475569" letterSpacing={0.3}>
            ← {oppName.toUpperCase()} ATTACK
          </text>
          <text x={PITCH_W} y={PITCH_H + 2.6} className="num" fontSize={1.7} fill="#475569" textAnchor="end" letterSpacing={0.3}>
            {/barcelona/i.test(focusName) ? 'BARÇA' : focusName.toUpperCase()} ATTACK →
          </text>
        </PitchSvg>

        {tip && (
          <div
            className="pointer-events-none absolute z-10 min-w-[170px] rounded-xl border border-line bg-[#0A0E1A]/95 px-3 py-2 shadow-xl"
            style={{
              left: Math.min(tip.left + 14, (box.current?.clientWidth ?? 600) - 190),
              top: Math.max(tip.top - 80, 6),
            }}
          >
            <p className="font-display text-sm font-semibold text-white">{tip.shot.player_name}</p>
            <p className="num mt-1 text-[11px] text-slate-400">
              {minuteLabel(tip.shot.minute, tip.shot.minute_added)}' · {tip.shot.result}
            </p>
            <p className="num text-[11px] text-slate-300">
              xG <span className="text-white">{fmtXg(tip.shot.expected_goals)}</span> · {tip.shot.situation}
            </p>
            {tip.shot.assist_player_name && <p className="num text-[11px] text-slate-400">assist {tip.shot.assist_player_name}</p>}
          </div>
        )}
        {shots.length === 0 && (
          <p className="num absolute inset-0 flex items-center justify-center text-xs text-slate-500">Waiting for shots…</p>
        )}
      </div>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-300">
        <div className="flex flex-wrap items-center gap-4">
          <Legend swatch={<Dot fill={GOLD} />} label="Goal" />
          <Legend swatch={<Dot fill={BLUE} />} label="On target" />
          <Legend swatch={<Dot stroke={BLUE} />} label="Off / blocked" />
          <Legend swatch={<Dot fill={GARNET} />} label="Opponent" />
        </div>
        <p className="num">
          {teamCode(focusName)} <span className="text-gold">{totals.focus.toFixed(2)}</span>
          <span className="mx-2 text-slate-600">·</span>
          {teamCode(oppName)} <span className="text-slate-100">{totals.opp.toFixed(2)}</span>
          <span className="ml-1 text-slate-500">xG</span>
        </p>
      </div>
    </section>
  )
}

function Dot({ fill, stroke }: { fill?: string; stroke?: string }) {
  return (
    <svg width="12" height="12" aria-hidden="true">
      <circle cx="6" cy="6" r="4.5" fill={fill ?? 'transparent'} stroke={stroke ?? 'none'} strokeWidth="1.5" />
    </svg>
  )
}

function Legend({ swatch, label }: { swatch: ReactNode; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      {swatch}
      {label}
    </span>
  )
}
