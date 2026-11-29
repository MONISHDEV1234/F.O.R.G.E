import { useEffect, useRef, useState } from 'react'
import type { MachineSummary } from '../types/forge'

/**
 * Subscribe to /api/stream/{machineId} via EventSource.
 * High-rate incoming payloads are buffered in a ref and flushed on
 * requestAnimationFrame so fast updates never flood React state.
 */
export function useMachineStream(machineId: string | undefined) {
  const latestRef = useRef<MachineSummary | null>(null)
  const dirtyRef = useRef(false)
  const rafRef = useRef<number | null>(null)
  const [snapshot, setSnapshot] = useState<MachineSummary | null>(null)
  const [connected, setConnected] = useState(false)

  useEffect(() => {
    if (!machineId || typeof EventSource === 'undefined') return

    const es = new EventSource(`/api/stream/${encodeURIComponent(machineId)}`)
    es.onopen = () => setConnected(true)
    es.onerror = () => setConnected(false)
    es.onmessage = (evt) => {
      try {
        latestRef.current = JSON.parse(evt.data) as MachineSummary
        dirtyRef.current = true
      } catch {
        // ignore malformed frame
      }
    }

    const tick = () => {
      if (dirtyRef.current && latestRef.current) {
        dirtyRef.current = false
        setSnapshot(latestRef.current)
      }
      rafRef.current = requestAnimationFrame(tick)
    }
    rafRef.current = requestAnimationFrame(tick)

    return () => {
      es.close()
      setConnected(false)
      if (rafRef.current !== null) cancelAnimationFrame(rafRef.current)
    }
  }, [machineId])

  return { snapshot, connected, latestRef }
}
