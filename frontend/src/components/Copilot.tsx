import { AnimatePresence, motion } from 'framer-motion'
import { BrainCircuit, ChevronDown, ChevronUp, Loader2, Send } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api, type AskResponse } from '../lib/api'

const CHIPS = ['Who scored & assisted?', 'Top-rated players', 'Shot breakdown']
const ASK_TIMEOUT_MS = 300_000

interface Turn {
  question: string
  answer?: AskResponse
  error?: string
}

export function Copilot({ matchId }: { matchId: number }) {
  const [open, setOpen] = useState(false)
  const [turns, setTurns] = useState<Turn[]>([])
  const [input, setInput] = useState('')
  const [busySince, setBusySince] = useState<number | null>(null)
  const [elapsed, setElapsed] = useState(0)
  const scroller = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (busySince === null) return
    const t = window.setInterval(() => setElapsed(Math.floor((Date.now() - busySince) / 1000)), 500)
    return () => window.clearInterval(t)
  }, [busySince])

  useEffect(() => {
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: 'smooth' })
  }, [turns, busySince])

  const ask = async (question: string) => {
    const q = question.trim()
    if (q.length < 3 || busySince !== null) return
    setInput('')
    setOpen(true)
    setTurns((t) => [...t, { question: q }])
    setBusySince(Date.now())
    setElapsed(0)
    const ctrl = new AbortController()
    const timer = window.setTimeout(() => ctrl.abort(), ASK_TIMEOUT_MS)
    try {
      const answer = await api.ask(q, matchId, ctrl.signal)
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, answer } : x)))
    } catch (e) {
      const msg = ctrl.signal.aborted ? 'Timed out waiting for the model.' : e instanceof Error ? e.message : String(e)
      setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, error: msg } : x)))
    } finally {
      window.clearTimeout(timer)
      setBusySince(null)
    }
  }

  return (
    <div className="fixed right-6 bottom-6 z-40 w-[min(440px,calc(100vw-3rem))]">
      <div className="card overflow-hidden !rounded-2xl shadow-[0_16px_48px_rgba(0,0,0,.55)]">
        <button
          onClick={() => setOpen((o) => !o)}
          aria-expanded={open}
          className="flex w-full items-center gap-3 px-4 py-3 text-left"
        >
          <span className="flex h-9 w-9 items-center justify-center rounded-xl" style={{ background: 'linear-gradient(135deg,#004D98,#A50044)' }}>
            <BrainCircuit className="h-5 w-5 text-gold" />
          </span>
          <span className="flex-1">
            <span className="block font-display text-base font-semibold text-white">GraphRAG Copilot</span>
            <span className="num block text-[11px] text-slate-500">match knowledge graph · FalkorDB + Gemini</span>
          </span>
          {open ? <ChevronDown className="h-4 w-4 text-slate-400" /> : <ChevronUp className="h-4 w-4 text-slate-400" />}
        </button>

        <AnimatePresence initial={false}>
          {open && (
            <motion.div initial={{ height: 0 }} animate={{ height: 'auto' }} exit={{ height: 0 }} className="overflow-hidden border-t border-line">
              <div ref={scroller} className="scroll-thin max-h-[380px] space-y-4 overflow-y-auto px-4 py-4">
                {turns.length === 0 && (
                  <p className="text-sm text-slate-500">Ask about scorers, ratings, shots or a player. Answers use only graph facts and stored commentary.</p>
                )}
                {turns.map((t, i) => (
                  <div key={i} className="space-y-2">
                    <p className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-blau px-3 py-2 text-sm text-white">{t.question}</p>
                    {t.answer && (
                      <div className="max-w-[95%] rounded-2xl rounded-bl-sm bg-[#0f1629] px-3 py-2.5">
                        <p className="text-sm leading-relaxed text-slate-100">{t.answer.answer}</p>
                        <details className="mt-2 text-[11px] text-slate-400">
                          <summary className="num cursor-pointer select-none hover:text-slate-200">sources ({t.answer.sources.length})</summary>
                          <ul className="num mt-1 space-y-0.5 break-all text-slate-500">
                            {t.answer.sources.map((s) => <li key={s}>{s}</li>)}
                          </ul>
                        </details>
                        {t.answer.cypher_used && (
                          <details className="mt-1 text-[11px] text-slate-400">
                            <summary className="num cursor-pointer select-none hover:text-slate-200">cypher_used</summary>
                            <pre className="num scroll-thin mt-1 max-h-40 overflow-auto rounded-lg bg-canvas p-2 text-[10px] leading-relaxed whitespace-pre-wrap text-slate-400">
                              {t.answer.cypher_used}
                            </pre>
                          </details>
                        )}
                      </div>
                    )}
                    {t.error && <p className="rounded-xl bg-red-500/10 px-3 py-2 text-sm text-red-300">{t.error}</p>}
                  </div>
                ))}
                {busySince !== null && (
                  <p className="num inline-flex items-center gap-2 text-[12px] text-slate-400" role="status">
                    <Loader2 className="h-3.5 w-3.5 animate-spin text-gold" />
                    Querying graph + commentary, then Gemini… {elapsed}s
                  </p>
                )}
              </div>
              <div className="flex flex-wrap gap-2 px-4 pb-3">
                {CHIPS.map((c) => (
                  <button
                    key={c}
                    onClick={() => void ask(c)}
                    disabled={busySince !== null}
                    className="num rounded-full border border-line px-2.5 py-1 text-[11px] text-slate-300 hover:border-gold/50 hover:text-gold disabled:opacity-50"
                  >
                    {c}
                  </button>
                ))}
              </div>
              <form
                onSubmit={(e) => {
                  e.preventDefault()
                  void ask(input)
                }}
                className="flex items-center gap-2 border-t border-line px-3 py-3"
              >
                <input
                  value={input}
                  onChange={(e) => setInput(e.target.value)}
                  placeholder="Ask the match graph…"
                  aria-label="Question"
                  className="flex-1 rounded-xl border border-line bg-canvas px-3 py-2 text-sm text-slate-100 placeholder:text-slate-600 focus:border-blau focus:outline-none"
                />
                <button type="submit" disabled={busySince !== null || input.trim().length < 3} aria-label="Send" className="rounded-xl bg-blau p-2 text-white disabled:opacity-40">
                  <Send className="h-4 w-4" />
                </button>
              </form>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </div>
  )
}
