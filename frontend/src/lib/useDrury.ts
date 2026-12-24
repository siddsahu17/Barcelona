import { useCallback, useEffect, useRef, useState } from 'react'
import { audioSrc, subscribe, type DruryLine } from './api'

export interface DruryRadio {
  lines: DruryLine[]
  latest: DruryLine | null
  playing: boolean
  enabled: boolean
  streamOpen: boolean
  toggle: () => void
}

/** Subscribes to match:{id}:audio via SSE and plays clips in arrival order (no overlap). */
export function useDrury(matchId: number): DruryRadio {
  const [lines, setLines] = useState<DruryLine[]>([])
  const [playing, setPlaying] = useState(false)
  const [enabled, setEnabled] = useState(false) // browsers require a user gesture before audio
  const [streamOpen, setStreamOpen] = useState(false)
  const audio = useRef<HTMLAudioElement | null>(null)
  const queue = useRef<string[]>([])
  const enabledRef = useRef(enabled)
  enabledRef.current = enabled

  const playNext = useCallback(() => {
    const el = audio.current
    const next = queue.current.shift()
    if (!el || !next) return
    el.src = next
    el.play().catch(() => setPlaying(false))
  }, [])

  useEffect(() => {
    const el = new Audio()
    el.preload = 'auto'
    el.onplay = () => setPlaying(true)
    el.onpause = () => setPlaying(false)
    el.onended = () => {
      setPlaying(false)
      playNext()
    }
    el.onerror = () => {
      setPlaying(false)
      playNext()
    }
    audio.current = el
    return () => {
      el.pause()
      audio.current = null
    }
  }, [playNext])

  useEffect(() => {
    setLines([])
    queue.current = []
    return subscribe(
      `/matches/${matchId}/audio/stream`,
      {
        DruryLine: (d) => {
          const line = d as DruryLine
          setLines((ls) => (ls.some((l) => l.event_id === line.event_id) ? ls : [...ls, line]))
          const src = audioSrc(line)
          if (src && enabledRef.current) {
            queue.current.push(src)
            if (audio.current?.paused) playNext()
          }
        },
      },
      setStreamOpen,
    )
  }, [matchId, playNext])

  const toggle = useCallback(() => {
    setEnabled((on) => {
      if (on) {
        queue.current = []
        audio.current?.pause()
      }
      return !on
    })
  }, [])

  return { lines, latest: lines.length ? lines[lines.length - 1] : null, playing, enabled, streamOpen, toggle }
}
