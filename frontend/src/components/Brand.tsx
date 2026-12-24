import { isBarca, pad2 } from '../lib/format'

/** Geometric hexagon mark: blau / grana halves inside a gold border. Original artwork, no club crest. */
export function HexMark({ size = 32 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <defs>
        <clipPath id="hex-clip">
          <path d="M16 2 28.1 9v14L16 30 3.9 23V9z" />
        </clipPath>
      </defs>
      <g clipPath="url(#hex-clip)">
        <rect width="16" height="32" fill="#004D98" />
        <rect x="16" width="16" height="32" fill="#A50044" />
        <path d="M16 2v28" stroke="#0A0E1A" strokeWidth="0.8" opacity="0.5" />
      </g>
      <path d="M16 2 28.1 9v14L16 30 3.9 23V9z" fill="none" stroke="#EDBB00" strokeWidth="2.2" strokeLinejoin="round" />
    </svg>
  )
}

/** Monogram pill for a team (no logos): Barça gets the blau-grana split, others a neutral slate. */
export function TeamPill({ code, name }: { code: string; name: string }) {
  const barca = isBarca(name)
  return (
    <span className="inline-flex items-center gap-1.5" title={name}>
      <span
        className="inline-block h-5 w-5 rounded-full ring-2 ring-[#0A0E1A]"
        style={{
          background: barca ? 'linear-gradient(90deg,#004D98 50%,#A50044 50%)' : 'linear-gradient(135deg,#64748b,#334155)',
        }}
        aria-hidden="true"
      />
      <span className="font-display text-[15px] font-bold tracking-wide text-slate-100">{code}</span>
    </span>
  )
}

/** Jersey-number circle badge used instead of player photos. */
export function JerseyBadge({
  number,
  barca = true,
  size = 34,
  selected = false,
}: {
  number: string | null
  barca?: boolean
  size?: number
  selected?: boolean
}) {
  return (
    <span
      className="num relative inline-flex shrink-0 items-center justify-center rounded-full font-bold text-white"
      style={{
        width: size,
        height: size,
        fontSize: size * 0.38,
        background: barca ? 'linear-gradient(90deg,#004D98 50%,#A50044 50%)' : 'linear-gradient(90deg,#334155 50%,#475569 50%)',
        boxShadow: selected ? '0 0 0 2px #EDBB00, 0 0 16px rgba(237,187,0,.45)' : '0 0 0 2px #1E293B',
      }}
    >
      {pad2(number)}
    </span>
  )
}
