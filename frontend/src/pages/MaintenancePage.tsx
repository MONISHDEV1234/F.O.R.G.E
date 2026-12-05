import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { fetchWorkOrders, updateWorkOrder } from '../api/client'
import { partLabel } from '../config/chartColors'
import { useHasRole } from '../store/useAuthStore'
import type { WorkOrder, WorkOrderPriority, WorkOrderStatus } from '../types/forge'
import { timeAgo } from '../utils/time'

const COLUMNS: Array<{ id: WorkOrderStatus; label: string; hint: string }> = [
  { id: 'pending', label: 'Pending approval', hint: 'An engineer approves or rejects' },
  { id: 'approved', label: 'Approved', hint: 'Ready to carry out' },
  { id: 'done', label: 'Done', hint: 'Completing resolves the linked alert' },
  { id: 'rejected', label: 'Rejected', hint: '' },
]

const PRIORITY_STYLE: Record<WorkOrderPriority, string> = {
  low: 'border-slate-700 text-slate-400',
  normal: 'border-slate-600 text-slate-300',
  high: 'border-amber-500/60 text-amber-200',
  urgent: 'border-red-500/60 text-red-200',
}

function WorkOrderCard({ wo }: { wo: WorkOrder }) {
  const qc = useQueryClient()
  const isEngineer = useHasRole('engineer')
  const [notes, setNotes] = useState(wo.notes ?? '')
  const [editing, setEditing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const update = useMutation({
    mutationFn: (body: Parameters<typeof updateWorkOrder>[1]) => updateWorkOrder(wo.id, body),
    onSuccess: () => {
      setEditing(false)
      setError(null)
      void qc.invalidateQueries({ queryKey: ['work-orders'] })
      void qc.invalidateQueries({ queryKey: ['alert-summary'] })
      void qc.invalidateQueries({ queryKey: ['alerts-lifecycle'] })
    },
    onError: (err) => setError(err instanceof Error ? err.message : 'Update failed'),
  })
  const btn = 'rounded border px-2 py-0.5 text-[11px] font-semibold disabled:opacity-50'

  return (
    <li data-testid={`work-order-${wo.id}`} className="flex flex-col gap-1.5 rounded border border-slate-800 bg-slate-950/70 p-2.5">
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-semibold leading-snug text-slate-100">{wo.title ?? `Work order #${wo.id}`}</p>
        <span className={`shrink-0 rounded border px-1.5 py-0.5 text-[10px] uppercase tracking-wider ${PRIORITY_STYLE[wo.priority] ?? PRIORITY_STYLE.normal}`}>
          {wo.priority}
        </span>
      </div>
      <p className="text-[11px] text-slate-400">
        <Link to={`/machines/${encodeURIComponent(wo.machine_id)}`} className="font-mono text-sky-300 hover:underline">{wo.machine_id}</Link>
        {' · '}{partLabel(wo.part_id)} · #{wo.id}
        {wo.alert_id != null && <> · alert #{wo.alert_id}</>}
      </p>
      {wo.suggested && <p className="text-[11px] text-slate-300"><span className="text-slate-500">Suggested: </span>{wo.suggested}</p>}
      {editing ? (
        <div className="flex flex-col gap-1">
          <textarea
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            rows={3}
            aria-label="Notes"
            className="rounded border border-slate-700 bg-slate-950 p-1.5 text-[11px] text-slate-100 focus:border-sky-400 focus:outline-none"
          />
          <div className="flex gap-1.5">
            <button type="button" className={`${btn} border-sky-500/60 text-sky-200`} onClick={() => update.mutate({ notes })}>Save</button>
            <button type="button" className={`${btn} border-slate-700 text-slate-400`} onClick={() => setEditing(false)}>Cancel</button>
          </div>
        </div>
      ) : (
        wo.notes && <p className="whitespace-pre-wrap text-[11px] text-slate-300"><span className="text-slate-500">Notes: </span>{wo.notes}</p>
      )}
      <p className="text-[10px] text-slate-500">
        Created {timeAgo(wo.created_at)}{wo.created_by ? ` by ${wo.created_by}` : ''}
        {wo.approved_by && ` · approved by ${wo.approved_by}`}
        {wo.completed_by && wo.completed_at && ` · done ${timeAgo(wo.completed_at)} by ${wo.completed_by}`}
      </p>
      <div className="flex flex-wrap gap-1.5">
        {wo.status === 'pending' && (
          <>
            <button type="button" disabled={!isEngineer || update.isPending} title={isEngineer ? undefined : 'Requires the engineer role'} className={`${btn} border-emerald-500/60 text-emerald-200`} onClick={() => update.mutate({ status: 'approved' })}>
              Approve
            </button>
            <button type="button" disabled={!isEngineer || update.isPending} title={isEngineer ? undefined : 'Requires the engineer role'} className={`${btn} border-red-500/50 text-red-200`} onClick={() => update.mutate({ status: 'rejected' })}>
              Reject
            </button>
          </>
        )}
        {wo.status === 'approved' && (
          <button type="button" disabled={update.isPending} className={`${btn} border-emerald-500/60 text-emerald-200`} onClick={() => update.mutate({ status: 'done', notes: notes || undefined })}>
            Mark done
          </button>
        )}
        {(wo.status === 'pending' || wo.status === 'approved') && !editing && (
          <button type="button" className={`${btn} border-slate-700 text-slate-300`} onClick={() => setEditing(true)}>
            {wo.notes ? 'Edit notes' : 'Add notes'}
          </button>
        )}
      </div>
      {error && <p role="alert" className="text-[11px] text-red-400">{error}</p>}
    </li>
  )
}

export function MaintenancePage() {
  const { data: orders = [], isLoading, isError } = useQuery({ queryKey: ['work-orders'], queryFn: () => fetchWorkOrders(), refetchInterval: 10_000 })

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-4">
      <div>
        <h1 className="text-2xl font-bold text-slate-100">Maintenance</h1>
        <p className="text-sm text-slate-400">
          Work orders raised from alerts (Alerts → “Create work order”). Engineers approve; anyone can mark approved work done.
        </p>
      </div>
      {isError ? (
        <p className="text-sm text-red-400">Failed to load work orders.</p>
      ) : isLoading ? (
        <p className="text-sm text-slate-400">Loading…</p>
      ) : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-4">
          {COLUMNS.map((col) => {
            const items = orders.filter((o) => o.status === col.id)
            return (
              <section key={col.id} aria-label={col.label} className="uk-panel flex flex-col gap-2 p-3">
                <header>
                  <h2 className="flex items-center justify-between text-xs font-semibold uppercase tracking-wider text-slate-300">
                    {col.label}
                    <span className="rounded-full bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">{items.length}</span>
                  </h2>
                  {col.hint && <p className="text-[10px] text-slate-500">{col.hint}</p>}
                </header>
                {items.length === 0 ? (
                  <p className="rounded border border-dashed border-slate-800 p-3 text-center text-[11px] text-slate-500">Nothing here</p>
                ) : (
                  <ul className="flex flex-col gap-2">
                    {items.map((wo) => (
                      <WorkOrderCard key={wo.id} wo={wo} />
                    ))}
                  </ul>
                )}
              </section>
            )
          })}
        </div>
      )}
    </div>
  )
}
