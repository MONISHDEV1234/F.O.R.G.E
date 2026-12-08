import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { learnOperatingPoint } from '../api/client'
import { useHasRole } from '../store/useAuthStore'
import type { MachineSummary } from '../types/forge'

const UNITS: Record<string, string> = { rpm: ' rpm', load_pct: ' % load' }

export function formatOperatingPoint(op: Record<string, number> | null | undefined): string {
  if (!op) return ''
  return Object.entries(op)
    .map(([k, v]) => (UNITS[k] ? `${Math.round(v)}${UNITS[k]}` : `${k} ${v}`))
    .join(' · ')
}

/**
 * Shown when some parts are at a speed/load their baseline has never seen. Those parts are not
 * scored (status C) until an engineer confirms the machine is healthy here and learns the point.
 */
export function OperatingPointBanner({ machine }: { machine: MachineSummary }) {
  const qc = useQueryClient()
  const canLearn = useHasRole('engineer')
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)
  const unlearned = machine.parts.filter((p) => p.operating_state === 'unlearned')
  const learn = useMutation({
    mutationFn: () => learnOperatingPoint(machine.machine_id),
    onSuccess: (res) => {
      void qc.invalidateQueries({ queryKey: ['machine', machine.machine_id] })
      const waiting = Object.keys(res.waiting)
      setMessage(
        waiting.length
          ? { ok: false, text: `Learned ${res.learned.length} part(s); ${waiting.join(', ')} still collecting data here. Try again shortly.` }
          : { ok: true, text: `Learned this operating point for ${res.learned.length} part(s).` },
      )
    },
    onError: (err) => setMessage({ ok: false, text: err instanceof Error ? err.message : 'Request failed' }),
  })
  if (unlearned.length === 0) {
    // Keep the confirmation visible after learning; the banner itself is no longer needed.
    return message?.ok ? (
      <p role="status" data-testid="operating-point-learned" className="uk-panel p-3 text-[11px] text-emerald-300">
        {message.text} Parts are being scored again.
      </p>
    ) : null
  }

  const needed = unlearned[0].pending_needed ?? 150
  const collected = Math.min(...unlearned.map((p) => p.pending_windows ?? 0))
  const ready = collected >= needed

  return (
    <div data-testid="operating-point-banner" className="uk-panel flex flex-col gap-1.5 border-blue-400/40 p-3 text-xs">
      <p className="font-semibold text-blue-200">
        New operating point{machine.operating_point ? `: ${formatOperatingPoint(machine.operating_point)}` : ''}
      </p>
      <p className="text-[11px] leading-snug text-slate-300">
        {unlearned.map((p) => p.label).join(', ')} {unlearned.length === 1 ? 'has' : 'have'} no baseline for this speed/load, so{' '}
        {unlearned.length === 1 ? 'it is' : 'they are'} not scored (status C) instead of raising false alarms.
        {machine.auto_learn_operating_points
          ? ' Auto-learn is on: it will be learned automatically.'
          : ' Learn it once the machine is running normally here.'}
      </p>
      {!machine.auto_learn_operating_points && (
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={!canLearn || !ready || learn.isPending}
            title={!canLearn ? 'Requires the engineer role' : !ready ? 'Still collecting data at this operating point' : undefined}
            onClick={() => learn.mutate()}
            className="rounded border border-blue-400/60 bg-blue-500/15 px-2 py-1 text-[11px] font-semibold text-blue-100 hover:bg-blue-500/25"
          >
            Learn this operating point
          </button>
          <span className="font-mono text-[10px] text-slate-400">
            {ready ? 'ready' : `collecting ${collected}/${needed}`}
          </span>
        </div>
      )}
      {message && <p role="status" className={`text-[11px] ${message.ok ? 'text-emerald-300' : 'text-amber-300'}`}>{message.text}</p>}
    </div>
  )
}
