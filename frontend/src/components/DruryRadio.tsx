import { AnimatePresence, motion } from 'framer-motion'
import { Radio, Volume2, VolumeX } from 'lucide-react'
import type { DruryRadio as Radio_ } from '../lib/useDrury'

const BARS = 26
// Deterministic per-bar heights so the idle equalizer isn't random on every render
const PEAKS = Array.from({ length: BARS }, (_, i) => 0.35 + ((Math.sin(i * 1.7) + 1) / 2) * 0.65)

export function DruryRadio({ radio }: { radio: Radio_ }) {
  const { latest, playing, enabled, streamOpen, toggle } = radio
  return (
    <section
      className="card relative overflow-hidden p-6"
      style={{ background: 'linear-gradient(160deg,#1a1430 0%,#131A2E 55%)' }}
      aria-labelledby="radio-title"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="eyebrow !text-gold/80">
            <Radio className="mr-1.5 inline h-3 w-3" /> Broadcast · Drury voice
          </p>
          <h2 id="radio-title" className="mt-1 font-display text-lg font-semibold text-white">AI Peter Drury Radio</h2>
        </div>
        <button
          onClick={toggle}
          aria-pressed={enabled}
          aria-label={enabled ? 'Mute Drury audio' : 'Enable Drury audio autoplay'}
          title={enabled ? 'Mute' : 'Enable autoplay'}
          className={`flex h-11 w-11 items-center justify-center rounded-full border transition-colors ${
            enabled ? 'border-gold/70 bg-gold/15 text-gold' : 'border-line text-slate-400 hover:text-slate-200'
          }`}
        >
          {enabled ? <Volume2 className="h-5 w-5" /> : <VolumeX className="h-5 w-5" />}
        </button>
      </div>

      <div className="mt-5 flex h-16 items-end gap-[5px]" aria-hidden="true">
        {PEAKS.map((peak, i) => (
          <motion.span
            key={i}
            className="flex-1 rounded-t-[3px] rounded-b-[1px] bg-gold"
            initial={false}
            animate={
              playing
                ? { height: [`${peak * 30}%`, `${peak * 100}%`, `${peak * 45}%`, `${peak * 85}%`, `${peak * 30}%`] }
                : { height: `${8 + peak * 10}%` }
            }
            transition={playing ? { duration: 0.9 + (i % 5) * 0.12, repeat: Infinity, ease: 'easeInOut' } : { duration: 0.4 }}
            style={{ opacity: playing ? 1 : 0.35 }}
          />
        ))}
      </div>

      <div className="mt-3 flex items-center justify-between">
        <span className="num inline-flex items-center gap-2 text-[11px] font-bold tracking-[0.16em]" style={{ color: streamOpen ? '#ef4444' : '#64748b' }}>
          <span className="h-1.5 w-1.5 rounded-full" style={{ background: streamOpen ? '#ef4444' : '#64748b' }} />
          {playing ? 'ON AIR' : streamOpen ? 'LIVE VOICE STREAMING' : 'VOICE STREAM OFFLINE'}
        </span>
        <span className="num text-[11px] text-slate-500">en-GB · neural voice</span>
      </div>

      <AnimatePresence mode="wait">
        {latest ? (
          <motion.blockquote
            key={latest.event_id}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            className="mt-5 border-l-2 border-gold/70 pl-4"
          >
            <span className="num mr-2 text-sm text-gold">{latest.minute}'</span>
            <span className="text-[15px] leading-relaxed text-slate-100 italic">“{latest.drury_text}”</span>
          </motion.blockquote>
        ) : (
          <p className="mt-5 border-l-2 border-line pl-4 text-sm text-slate-500">
            Waiting for the commentary agent. Start Replay Mode with the agent running to hear Drury lines.
          </p>
        )}
      </AnimatePresence>
      {!enabled && latest && <p className="num mt-3 text-[11px] text-slate-500">Audio muted · tap the speaker to autoplay</p>}
    </section>
  )
}
