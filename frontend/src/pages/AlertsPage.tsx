import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { acknowledgeAlert, createWorkOrder, fetchAlertPage, fetchAlertSummary, resolveAlert } from '../api/client'
import { NamurBadge } from '../components/NamurBadge'
import { partLabel } from '../config/chartColors'
import type { AlertRecord, AlertStatus } from '../types/forge'
import { formatDateTime, formatDuration, timeAgo } from '../utils/time'

const TABS: Array<{ id: AlertStatus; label: string }> = [
  { id: 'open', label: 'Open' },
  { id: 'acknowledged', label: 'Acknowledged' },
  { id: 'resolved', label: 'Resolved' },
]

function AlertCard({ alert }: { alert: AlertRecord }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [note, setNote] = useState('')
  const [resolving, setResolving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['alerts-lifecycle'] })
    void qc.invalidateQueries({ queryKey: ['alert-summary'] })
    void qc.invalidateQueries({ queryKey: ['alert-page'] })
  }
  const onError = (err: unknown) => setError(err instanceof Error ? err.message : 'Request failed')
  const ack = useMutation({ mutationFn: () => acknowledgeAlert(alert.id), onSuccess: refresh, onError })
  const resolve = useMutation({
    mutationFn: () => resolveAlert(alert.id, note.trim() || undefined),
    onSuccess: () => {
      setResolving(false)
      refresh()
    },
    onError,
  })
  const workOrder = useMutation({
    mutationFn: () => createWorkOrder({ alert_id: alert.id, priority: alert.namur_state === 'F' ? 'high' : 'normal' }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ['work-orders'] })
      navigate('/maintenance')
    },
    onError,
  })

  const status = alert.status ?? 'open'
  const lastTs = alert.last_ts ?? alert.ts
  const busy = ack.isPending || resolve.isPending || workOrder.isPending

  return (
    <li data-testid={`alert-card-${alert.id}`} className="uk-panel flex flex-col gap-2 p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex items-center gap-2">
          <NamurBadge code={alert.namur_state} />
          <div>
            <p className="text-sm font-semibold text-slate-100">
              {partLabel(alert.part_id)}{' '}
              <span className="font-normal text-slate-400">on</span>{' '}
              <Link to={`/machines/${encodeURIComponent(alert.machine_id)}`} className="font-mono text-sky-300 hover:underline">
                {alert.machine_id}
              </Link>
            </p>
            <p className="text-[11px] text-slate-400">
              Started {formatDateTime(alert.ts)} · last seen {timeAgo(lastTs)} · lasted {formatDuration(lastTs - alert.ts)} ·{' '}
              {alert.occurrences ?? 1} alarm{(alert.occurrences ?? 1) === 1 ? '' : 's'}
            </p>
          </div>
        </div>
        <div className="text-right">
          <p className="font-mono text-lg font-bold text-slate-100">{(alert.peak_risk ?? alert.risk_score).toFixed(1)}</p>
          <p className="text-[10px] uppercase tracking-wider text-slate-500">peak risk</p>
        </div>
      </div>

      <p className="text-xs text-slate-300">{alert.explanation ?? '—'}</p>
      {alert.top_sensor && (
        <p className="text-[11px] text-slate-400">
          Top deviating feature: <span className="font-mono text-slate-200">{alert.top_sensor}</span>
        </p>
      )}

      {(alert.acked_by || alert.resolved_by || alert.resolution_note) && (
        <p className="text-[11px] text-slate-400">
          {alert.acked_by && alert.acked_at && <>Acknowledged by {alert.acked_by} {timeAgo(alert.acked_at)}. </>}
          {alert.resolved_by && alert.resolved_at && <>Resolved by {alert.resolved_by} {timeAgo(alert.resolved_at)}. </>}
          {alert.resolution_note && <span className="italic">“{alert.resolution_note}”</span>}
        </p>
      )}

      {status !== 'resolved' && (
        <div className="flex flex-wrap items-center gap-2 border-t border-slate-800 pt-2">
          {status === 'open' && (
            <button type="button" disabled={busy} onClick={() => ack.mutate()} className="rounded border border-sky-500/50 bg-sky-500/10 px-2.5 py-1 text-xs font-semibold text-sky-200 hover:bg-sky-500/20">
              Acknowledge
            </button>
          )}
          {!resolving ? (
            <button type="button" disabled={busy} onClick={() => setResolving(true)} className="rounded border border-emerald-500/50 bg-emerald-500/10 px-2.5 py-1 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/20">
              Resolve…
            </button>
          ) : (
            <form
              className="flex flex-1 flex-wrap items-center gap-2"
              onSubmit={(e) => {
                e.preventDefault()
                resolve.mutate()
              }}
            >
              <input
                autoFocus
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="What was done? (optional)"
                aria-label="Resolution note"
                className="min-w-48 flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 focus:border-emerald-400 focus:outline-none"
              />
              <button type="submit" disabled={busy} className="rounded bg-emerald-500 px-2.5 py-1 text-xs font-bold text-slate-950">
                Resolve
              </button>
              <button type="button" onClick={() => setResolving(false)} className="text-xs text-slate-400 hover:text-slate-200">
                Cancel
              </button>
            </form>
          )}
          <button type="button" disabled={busy} onClick={() => workOrder.mutate()} className="rounded border border-amber-500/50 bg-amber-500/10 px-2.5 py-1 text-xs font-semibold text-amber-200 hover:bg-amber-500/20">
            Create work order
          </button>
        </div>
      )}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </li>
  )
}

export function AlertsPage() {
  const [tab, setTab] = useState<AlertStatus>('open')
  const { data: summary } = useQuery({ queryKey: ['alert-summary'], queryFn: fetchAlertSummary, refetchInterval: 5_000 })
  const { data, isLoading, isError } = useQuery({
    queryKey: ['alerts-lifecycle', tab],
    queryFn: () => fetchAlertPage({ statuses: [tab], limit: 100 }),
    refetchInterval: 5_000,
  })
  const alerts = data?.alerts ?? []
  const counts: Partial<Record<AlertStatus, number>> = { open: summary?.open, acknowledged: summary?.acknowledged }

  return (
    <div className="mx-auto flex w-full max-w-5xl flex-col gap-4">
      <div>
        <h1 className="text-2xl font-bold text-slate-100">Alerts</h1>
        <p className="text-sm text-slate-400">
          One card per alarm episode: repeated O/F alarms on the same part are grouped until the part has been quiet
          for 5 minutes or the episode is resolved.
        </p>
      </div>

      <div role="tablist" aria-label="Alert status" className="flex gap-1 border-b border-slate-800">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            aria-selected={tab === t.id}
            onClick={() => setTab(t.id)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm ${tab === t.id ? 'border-sky-400 text-sky-200' : 'border-transparent text-slate-400 hover:text-slate-200'}`}
          >
            {t.label}
            {counts[t.id] !== undefined && (
              <span className="ml-1.5 rounded-full bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">{counts[t.id]}</span>
            )}
          </button>
        ))}
      </div>

      {isError ? (
        <p className="text-sm text-red-400">Failed to load alerts.</p>
      ) : isLoading ? (
        <p className="text-sm text-slate-400">Loading…</p>
      ) : alerts.length === 0 ? (
        <p className="uk-panel p-8 text-center text-sm text-slate-400">
          {tab === 'open' ? 'No open alerts. All monitored parts are within their learned baseline.' : `No ${tab} alerts.`}
        </p>
      ) : (
        <ul className="flex flex-col gap-2">
          {alerts.map((a) => (
            <AlertCard key={a.id} alert={a} />
          ))}
        </ul>
      )}
    </div>
  )
}
