import { AnimatePresence, motion } from 'framer-motion'
import { MousePointerClick, Timer, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { api, type GraphEdge, type GraphNode, type TacticalGraph as Graph } from '../lib/api'
import { fmtXg, isBarca, pad2, teamCode } from '../lib/format'
import { JerseyBadge } from './Brand'
import { PITCH_H, PITCH_W, PitchSvg } from './Pitch'

const BENCH_Y = PITCH_H + 8
const NODE_R = 3.3

function positions(nodes: GraphNode[]): Map<number, { x: number; y: number }> {
  const pos = new Map<number, { x: number; y: number }>()
  const bench = nodes.filter((n) => n.layout_x === null || n.layout_y === null)
  for (const n of nodes) {
    if (n.layout_x !== null && n.layout_y !== null) pos.set(n.player_id, { x: n.layout_x * PITCH_W, y: n.layout_y * PITCH_H })
  }
  bench.forEach((n, i) => pos.set(n.player_id, { x: ((i + 1) * PITCH_W) / (bench.length + 1), y: BENCH_Y }))
  return pos
}

function curve(a: { x: number; y: number }, b: { x: number; y: number }, bend = 0.18): string {
  const mx = (a.x + b.x) / 2
  const my = (a.y + b.y) / 2
  const dx = b.x - a.x
  const dy = b.y - a.y
  return `M${a.x} ${a.y}Q${mx - dy * bend} ${my + dx * bend} ${b.x} ${b.y}`
}

export function TacticalGraph({ matchId }: { matchId: number }) {
  const [teamId, setTeamId] = useState<number | undefined>(undefined)
  const [graph, setGraph] = useState<Graph | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<number | null>(null)

  useEffect(() => {
    setSelected(null)
    api
      .graph(matchId, teamId)
      .then((g) => {
        setGraph(g)
        setError(null)
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
  }, [matchId, teamId])

  const pos = useMemo(() => positions(graph?.nodes ?? []), [graph])
  const byId = useMemo(() => new Map((graph?.nodes ?? []).map((n) => [n.player_id, n])), [graph])
  const barca = graph ? isBarca(graph.team_name) : true
  const node = selected !== null ? byId.get(selected) ?? null : null
  const touches = (e: GraphEdge) => selected !== null && (e.source === selected || e.target === selected)
  const hasBench = (graph?.nodes ?? []).some((n) => n.layout_x === null)
  const labels = useMemo(() => {
    const last = (n: GraphNode) => n.name.split(' ').slice(-1)[0]
    const counts = new Map<string, number>()
    for (const n of graph?.nodes ?? []) counts.set(last(n), (counts.get(last(n)) ?? 0) + 1)
    return new Map(
      (graph?.nodes ?? []).map((n) => {
        const parts = n.name.split(' ')
        const dup = (counts.get(last(n)) ?? 0) > 1 && parts.length > 1
        return [n.player_id, dup ? `${parts[0][0]}. ${last(n)}` : last(n)]
      }),
    )
  }, [graph])

  return (
    <section className="card p-6" aria-labelledby="graph-title">
      <div className="mb-5 flex flex-wrap items-start justify-between gap-4">
        <div>
          <p className="eyebrow">Graph store · FalkorDB · {graph?.formation ?? '—'}</p>
          <h2 id="graph-title" className="mt-1 font-display text-lg font-semibold text-white">Tactical Passing Graph</h2>
        </div>
        <div className="flex flex-wrap items-center gap-4 text-[11px] text-slate-400">
          {graph && (
            <div className="flex overflow-hidden rounded-full border border-line" role="radiogroup" aria-label="Team">
              {graph.teams.map((t) => (
                <button
                  key={t.team_id}
                  role="radio"
                  aria-checked={graph.team_id === t.team_id}
                  onClick={() => setTeamId(t.team_id)}
                  className={`num px-3 py-1 text-[11px] ${graph.team_id === t.team_id ? 'bg-blau text-white' : 'text-slate-400 hover:text-slate-200'}`}
                >
                  {teamCode(t.name)}
                </button>
              ))}
            </div>
          )}
          <span className="num inline-flex items-center gap-1.5"><span className="h-[3px] w-5 rounded bg-[#3B82F6]" /> pass link (width = volume)</span>
          <span className="num inline-flex items-center gap-1.5"><span className="h-[3px] w-5 rounded bg-gold" /> assist → goal</span>
          <span className="num inline-flex items-center gap-1.5"><MousePointerClick className="h-3.5 w-3.5" /> click a node</span>
        </div>
      </div>

      {error && <p className="num mb-3 text-sm text-red-400">Graph unavailable: {error}</p>}
      {graph && !graph.pass_network_available && (
        <p className="num mb-3 inline-flex items-center gap-2 rounded-full border border-gold/30 bg-gold/10 px-3 py-1 text-[11px] text-gold">
          <Timer className="h-3.5 w-3.5" /> Pass network awaiting batch feed · showing lineup + assist links
        </p>
      )}

      <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_300px]">
        <div className="mx-auto w-full max-w-[1020px] rounded-2xl border border-line bg-[#0c1325] p-3">
          <PitchSvg label={`${graph?.team_name ?? 'Team'} tactical graph`} extraHeight={hasBench ? 13 : 0}>
            <defs>
              <linearGradient id="node-barca" x1="0" x2="1">
                <stop offset="50%" stopColor="#004D98" />
                <stop offset="50%" stopColor="#A50044" />
              </linearGradient>
              <linearGradient id="node-other" x1="0" x2="1">
                <stop offset="50%" stopColor="#334155" />
                <stop offset="50%" stopColor="#475569" />
              </linearGradient>
              <filter id="edge-glow" x="-20%" y="-20%" width="140%" height="140%">
                <feGaussianBlur stdDeviation="0.9" />
              </filter>
              <marker id="arrow-gold" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="4" markerHeight="4" orient="auto-start-reverse">
                <path d="M0 0L10 5L0 10z" fill="#EDBB00" />
              </marker>
            </defs>
            {hasBench && (
              <text x={1} y={BENCH_Y - 4.5} fontSize={2} fill="#475569" className="num" letterSpacing={0.4}>
                SUBSTITUTES USED
              </text>
            )}

            {graph?.edges.map((e, i) => {
              const a = pos.get(e.source)
              const b = pos.get(e.target)
              if (!a || !b) return null
              const assist = e.type === 'assist'
              const color = assist ? '#EDBB00' : '#3B82F6'
              const width = assist ? 0.9 : 0.4 + Math.min(e.weight, 40) * 0.05
              const dim = selected !== null && !touches(e)
              const d = curve(a, b)
              return (
                <g key={i} opacity={dim ? 0.15 : 1} style={{ transition: 'opacity .25s' }}>
                  <path d={d} stroke={color} strokeWidth={width * 2.6} fill="none" opacity={0.35} filter="url(#edge-glow)" />
                  <path d={d} stroke={color} strokeWidth={width} fill="none" strokeLinecap="round" markerEnd={assist ? 'url(#arrow-gold)' : undefined} />
                  {assist && e.minute && (
                    <text x={(a.x + b.x) / 2} y={(a.y + b.y) / 2 - 1.5} fontSize={2} fill="#EDBB00" textAnchor="middle" className="num">
                      {e.minute}'
                    </text>
                  )}
                </g>
              )
            })}

            {graph?.nodes.map((n) => {
              const p = pos.get(n.player_id)
              if (!p) return null
              const isSel = n.player_id === selected
              const dim = selected !== null && !isSel && !graph.edges.some((e) => touches(e) && (e.source === n.player_id || e.target === n.player_id))
              return (
                <g
                  key={n.player_id}
                  transform={`translate(${p.x} ${p.y})`}
                  onClick={() => setSelected(isSel ? null : n.player_id)}
                  onKeyDown={(ev) => (ev.key === 'Enter' || ev.key === ' ') && setSelected(isSel ? null : n.player_id)}
                  role="button"
                  tabIndex={0}
                  aria-pressed={isSel}
                  aria-label={`${n.name}, number ${pad2(n.shirt_number)}`}
                  className="cursor-pointer outline-none"
                  opacity={dim ? 0.35 : 1}
                  style={{ transition: 'opacity .25s' }}
                >
                  <circle r={NODE_R + 1.6} fill="transparent" />
                  <circle r={NODE_R} fill={`url(#${barca ? 'node-barca' : 'node-other'})`} stroke={isSel ? '#EDBB00' : '#1E293B'} strokeWidth={isSel ? 0.7 : 0.45} />
                  {n.goals > 0 && <circle cx={NODE_R * 0.75} cy={-NODE_R * 0.75} r={0.85} fill="#EDBB00" stroke="#0A0E1A" strokeWidth={0.25} />}
                  <text y={0.95} textAnchor="middle" fontSize={2.6} fontWeight={700} fill="#fff" className="num">
                    {pad2(n.shirt_number)}
                  </text>
                  <text y={NODE_R + 2.6} textAnchor="middle" fontSize={1.9} fontWeight={600} fill="#cbd5e1" style={{ fontFamily: 'var(--font-display)' }}>
                    {labels.get(n.player_id)}
                  </text>
                </g>
              )
            })}
          </PitchSvg>
        </div>

        <AnimatePresence mode="wait">
          {node ? (
            <motion.aside
              key={node.player_id}
              initial={{ opacity: 0, x: 24 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: 24 }}
              className="rounded-2xl border border-line bg-[#0f1629] p-5"
              aria-label={`${node.name} stats`}
            >
              <div className="flex items-start justify-between">
                <div className="flex items-center gap-3">
                  <JerseyBadge number={node.shirt_number} barca={barca} size={44} selected />
                  <div>
                    <p className="font-display text-base font-semibold text-white">{node.name}</p>
                    <p className="num text-[11px] text-slate-500">{node.role === 'sub' ? 'Substitute' : 'Starter'} · {graph?.team_name}</p>
                  </div>
                </div>
                <button onClick={() => setSelected(null)} aria-label="Close" className="text-slate-500 hover:text-slate-200">
                  <X className="h-4 w-4" />
                </button>
              </div>
              <dl className="num mt-5 grid grid-cols-3 gap-3 text-center">
                {([
                  ['Rating', node.rating?.toFixed(1) ?? '—'],
                  ['Minutes', node.minutes ? `${node.minutes}'` : '—'],
                  ['Shots', String(node.shots)],
                  ['xG', fmtXg(node.xG)],
                  ['xA', fmtXg(node.xA)],
                  ['G / A', `${node.goals} / ${node.assists}`],
                ] as const).map(([k, v]) => (
                  <div key={k} className="rounded-xl bg-card px-2 py-2.5">
                    <dt className="text-[10px] tracking-[0.14em] text-slate-500 uppercase">{k}</dt>
                    <dd className={`mt-1 text-base font-bold ${k === 'Rating' && (node.rating ?? 0) >= 8 ? 'text-gold' : 'text-slate-100'}`}>{v}</dd>
                  </div>
                ))}
              </dl>
              <ul className="mt-4 space-y-1.5 text-[13px] text-slate-300">
                {graph?.edges
                  .filter((e) => e.type === 'assist' && (e.source === node.player_id || e.target === node.player_id))
                  .map((e, i) => (
                    <li key={i} className="num text-[12px]">
                      {e.source === node.player_id
                        ? `Assisted ${byId.get(e.target)?.name ?? 'a teammate'} · ${e.minute}'`
                        : `Goal from ${byId.get(e.source)?.name ?? 'a teammate'}'s assist · ${e.minute}'`}
                    </li>
                  ))}
              </ul>
            </motion.aside>
          ) : (
            <motion.aside
              key="hint"
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              className="flex items-center justify-center rounded-2xl border border-dashed border-line p-6 text-center text-sm text-slate-500"
            >
              Select a player node to see rating, minutes, xG, xA and their goal links.
            </motion.aside>
          )}
        </AnimatePresence>
      </div>
    </section>
  )
}
