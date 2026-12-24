import type { CommentaryEntry, ShotEvent } from './api'

/** "Barcelona" -> BAR, "Real Sociedad" -> RSO, "Manchester City" -> MCI. */
export function teamCode(name: string): string {
  const words = name.replace(/[^\p{L}\s]/gu, '').split(/\s+/).filter(Boolean)
  if (words.length === 0) return '???'
  if (words.length === 1) return words[0].slice(0, 3).toUpperCase()
  return (words[0][0] + words[words.length - 1].slice(0, 2)).toUpperCase()
}

export const isBarca = (name: string) => /barcelona|barça/i.test(name)

export function minuteLabel(minute: number, added: number | null | undefined): string {
  return added !== null && added !== undefined && added >= 0 ? `${minute}+${added}` : String(minute)
}

/** Parse "90+4" -> {minute: 90, added: 4}. */
export function parseMinute(label: string | null | undefined): { minute: number; added: number } {
  if (!label) return { minute: 0, added: 0 }
  const [m, a] = label.split('+')
  return { minute: Number(m) || 0, added: Number(a) || 0 }
}

/** Monotonic chart clock: added time sits inside its half (45+4 -> 45.4), never past the restart. */
export const clockOf = (minute: number, added: number | null | undefined) =>
  minute + Math.min(Math.max(added ?? 0, 0), 9) / 10

/** Sort key for commentary: ticker summaries are stored at minute 0 but belong at HT / FT. */
export function commentaryKey(c: Pick<CommentaryEntry, 'minute' | 'minute_added' | 'event_type'>): number {
  if (c.event_type === 'post_match_summary') return 1e6
  if (c.event_type === 'half_time_summary') return 45.99
  return clockOf(c.minute, c.minute_added)
}

export const shotKey = (s: ShotEvent) => clockOf(s.minute, s.minute_added)

export const fmtXg = (v: number | null | undefined) => (v === null || v === undefined ? '—' : v.toFixed(2))

export const pad2 = (n: string | null) => (n ? n.padStart(2, '0') : '—')
