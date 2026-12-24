import { AnimatePresence, motion } from 'framer-motion'
import { ArrowLeftRight, FileText, Flag, Goal, Sparkles, Users, Zap } from 'lucide-react'
import { useMemo, useState } from 'react'
import type { CommentaryEntry, DruryLine } from '../lib/api'
import { clockOf, commentaryKey, minuteLabel, parseMinute } from '../lib/format'

type Item =
  | { kind: 'entry'; key: number; seq: number; entry: CommentaryEntry }
  | { kind: 'drury'; key: number; seq: number; line: DruryLine }

function EntryIcon({ type }: { type: string }) {
  const cls = 'h-4 w-4 shrink-0'
  if (type === 'g') return <Goal className={`${cls} text-gold`} aria-label="Goal" />
  if (type === 'yc') return <span className="mt-0.5 h-4 w-3 shrink-0 rounded-[2px] bg-yellow-400" aria-label="Yellow card" />
  if (type === 'rc') return <span className="mt-0.5 h-4 w-3 shrink-0 rounded-[2px] bg-red-500" aria-label="Red card" />
  if (type === 'si') return <ArrowLeftRight className={`${cls} text-slate-500`} aria-label="Substitution" />
  if (type === 'highlight' || type === 'as') return <Zap className={`${cls} text-slate-400`} aria-label="Highlight" />
  if (type.endsWith('summary')) return <FileText className={`${cls} text-slate-500`} aria-label="Summary" />
  if (type === 'team_news' || type === 'lineup') return <Users className={`${cls} text-slate-500`} aria-label="Team news" />
  return <Flag className={`${cls} text-slate-500`} aria-label="Commentary" />
}

function minuteText(e: CommentaryEntry): string {
  if (e.event_type === 'post_match_summary') return 'FT'
  if (e.event_type === 'half_time_summary') return 'HT'
  if (e.minute === 0) return 'PRE'
  return `${minuteLabel(e.minute, e.minute_added)}'`
}

function EntryText({ entry }: { entry: CommentaryEntry }) {
  const [open, setOpen] = useState(false)
  const long = entry.text.length > 280
  const cls = `text-[14px] leading-relaxed ${entry.event_type === 'g' ? 'font-medium text-slate-100' : 'text-slate-400'}`
  if (!long) return <p className={cls}>{entry.text}</p>
  return (
    <div>
      <p className={`${cls} ${open ? '' : 'line-clamp-4'}`}>{entry.text}</p>
      <button onClick={() => setOpen((o) => !o)} className="num mt-1 text-[11px] text-gold/80 hover:text-gold" aria-expanded={open}>
        {open ? 'show less' : 'read more'}
      </button>
    </div>
  )
}

export function CommentaryFeed({ commentary, drury }: { commentary: CommentaryEntry[]; drury: DruryLine[] }) {
  const items = useMemo<Item[]>(() => {
    const all: Item[] = [
      ...commentary.map((entry, seq): Item => ({ kind: 'entry', key: commentaryKey(entry), seq, entry })),
      ...drury.map((line, seq): Item => {
        const { minute, added } = parseMinute(line.minute)
        return { kind: 'drury', key: clockOf(minute, added) + 0.001, seq, line }
      }),
    ]
    return all.sort((a, b) => b.key - a.key || b.seq - a.seq) // newest first
  }, [commentary, drury])

  return (
    <section className="card flex min-h-0 flex-col p-6" aria-labelledby="feed-title">
      <div className="mb-4 flex items-start justify-between">
        <div>
          <p className="eyebrow">Live timeline</p>
          <h2 id="feed-title" className="mt-1 font-display text-lg font-semibold text-white">Live Commentary</h2>
        </div>
        <span className="num text-[11px] text-slate-500">{commentary.length} events</span>
      </div>
      <ol className="scroll-thin -mr-2 max-h-[560px] space-y-5 overflow-y-auto pr-3" aria-live="polite">
        <AnimatePresence initial={false}>
          {items.map((it) =>
            it.kind === 'drury' ? (
              <motion.li
                key={`d-${it.line.event_id}`}
                layout
                initial={{ opacity: 0, y: -8 }}
                animate={{ opacity: 1, y: 0 }}
                className="relative overflow-hidden rounded-2xl bg-[#1b1530] p-4 pl-5"
              >
                <span className="absolute inset-y-0 left-0 w-[3px]" style={{ background: 'linear-gradient(180deg,#A50044,#EDBB00)' }} />
                <div className="mb-2 flex items-center gap-2">
                  <span className="num text-sm font-bold text-gold">{it.line.minute}'</span>
                  <span className="num inline-flex items-center gap-1 rounded-md bg-gold/15 px-1.5 py-0.5 text-[10px] font-bold tracking-[0.14em] text-gold">
                    <Sparkles className="h-3 w-3" /> AI DRURY
                  </span>
                </div>
                <p className="text-[15px] leading-relaxed text-slate-100 italic">{it.line.drury_text}</p>
                <p className="num mt-2 text-[11px] text-slate-500">from: {it.line.raw_text.slice(0, 110)}</p>
              </motion.li>
            ) : (
              <motion.li
                key={it.entry.event_id}
                layout
                initial={{ opacity: 0, y: -8 }}
                animate={{ opacity: 1, y: 0 }}
                className="grid grid-cols-[44px_20px_1fr] gap-2"
              >
                <span className="num pt-0.5 text-right text-xs text-slate-500">{minuteText(it.entry)}</span>
                <EntryIcon type={it.entry.event_type} />
                <EntryText entry={it.entry} />
              </motion.li>
            ),
          )}
        </AnimatePresence>
        {items.length === 0 && <li className="text-sm text-slate-500">No commentary yet.</li>}
      </ol>
    </section>
  )
}
