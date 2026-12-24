import type { ReactNode } from 'react'

/** 105 x 68 m pitch in metres (FotMob shot coordinates use the same units). */
export const PITCH_W = 105
export const PITCH_H = 68
const LINE = '#2a3a5c'

export function PitchLines() {
  const pa = { d: 16.5, y0: (PITCH_H - 40.32) / 2 }
  const ga = { d: 5.5, y0: (PITCH_H - 18.32) / 2 }
  const goal = { y0: (PITCH_H - 7.32) / 2 }
  return (
    <g fill="none" stroke={LINE} strokeWidth={0.3}>
      {Array.from({ length: 10 }, (_, i) => (
        <rect key={i} x={i * 10.5} y={0} width={10.5} height={PITCH_H} fill={i % 2 ? '#0f1629' : '#111a30'} stroke="none" />
      ))}
      <rect x={0} y={0} width={PITCH_W} height={PITCH_H} />
      <line x1={PITCH_W / 2} y1={0} x2={PITCH_W / 2} y2={PITCH_H} />
      <circle cx={PITCH_W / 2} cy={PITCH_H / 2} r={9.15} />
      <circle cx={PITCH_W / 2} cy={PITCH_H / 2} r={0.35} fill={LINE} />
      {[0, 1].map((side) => {
        const x = (d: number) => (side ? PITCH_W - d : d)
        const w = (d: number) => (side ? -d : d)
        return (
          <g key={side}>
            <path d={`M${x(0)} ${pa.y0}h${w(pa.d)}v40.32h${w(-pa.d)}`} />
            <path d={`M${x(0)} ${ga.y0}h${w(ga.d)}v18.32h${w(-ga.d)}`} />
            <path d={`M${x(0)} ${goal.y0}h${w(-1.6)}v7.32h${w(1.6)}`} />
            <circle cx={x(11)} cy={PITCH_H / 2} r={0.35} fill={LINE} />
            <path
              d={`M${x(16.5)} ${PITCH_H / 2 - 7.31}A9.15 9.15 0 0 ${side ? 0 : 1} ${x(16.5)} ${PITCH_H / 2 + 7.31}`}
            />
          </g>
        )
      })}
    </g>
  )
}

export function PitchSvg({ children, extraHeight = 0, label }: { children?: ReactNode; extraHeight?: number; label: string }) {
  return (
    <svg viewBox={`-3 -3 ${PITCH_W + 6} ${PITCH_H + 6 + extraHeight}`} className="block h-auto w-full" role="img" aria-label={label}>
      <PitchLines />
      {children}
    </svg>
  )
}
