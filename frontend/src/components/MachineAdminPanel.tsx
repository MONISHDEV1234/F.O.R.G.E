import { useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { deleteMachine, relearnMachine, renameMachine } from '../api/client'
import { useHasRole } from '../store/useAuthStore'
import type { MachineSummary } from '../types/forge'

/** Rename, re-learn baseline (engineer) and delete (admin) for one machine. */
export function MachineAdminPanel({ machine, onClose }: { machine: MachineSummary; onClose: () => void }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const isEngineer = useHasRole('engineer')
  const isAdmin = useHasRole('admin')
  const [name, setName] = useState(machine.display_name || machine.machine_id)
  const [confirmRelearn, setConfirmRelearn] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [purge, setPurge] = useState(false)
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null)

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ['machines'] })
    void qc.invalidateQueries({ queryKey: ['machine', machine.machine_id] })
  }
  const onError = (err: unknown) => setMessage({ ok: false, text: err instanceof Error ? err.message : 'Request failed' })

  const rename = useMutation({
    mutationFn: () => renameMachine(machine.machine_id, name.trim()),
    onSuccess: () => {
      refresh()
      setMessage({ ok: true, text: 'Name saved.' })
    },
    onError,
  })
  const relearn = useMutation({
    mutationFn: () => relearnMachine(machine.machine_id),
    onSuccess: () => {
      refresh()
      setConfirmRelearn(false)
      setMessage({ ok: true, text: 'Baseline cleared. The machine is collecting a fresh healthy baseline.' })
    },
    onError,
  })
  const remove = useMutation({
    mutationFn: () => deleteMachine(machine.machine_id, purge),
    onSuccess: () => {
      refresh()
      navigate('/fleet')
    },
    onError,
  })

  const btn = 'rounded border px-2 py-1 text-[11px] font-semibold'
  return (
    <div data-testid="machine-admin-panel" className="uk-panel flex flex-col gap-3 p-3 text-xs text-slate-200">
      <div className="flex items-center justify-between border-b border-slate-800 pb-2">
        <span className="font-semibold text-sky-300">Manage {machine.machine_id}</span>
        <button type="button" onClick={onClose} className="text-xs text-slate-400 hover:text-slate-200">Close</button>
      </div>

      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(e) => {
          e.preventDefault()
          rename.mutate()
        }}
      >
        <label className="flex flex-1 flex-col gap-1 text-[11px] text-slate-400">
          Display name
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={80}
            disabled={!isEngineer}
            className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 focus:border-sky-400 focus:outline-none"
          />
        </label>
        <button type="submit" disabled={!isEngineer || !name.trim() || rename.isPending} className={`${btn} border-sky-500/60 text-sky-200`}>
          Save
        </button>
      </form>

      <div className="flex flex-col gap-1">
        <p className="text-[11px] text-slate-400">
          Re-learn after maintenance or a change in operating conditions: the current model is discarded and the
          machine collects a new healthy baseline. Only do this while the machine runs normally.
        </p>
        {!confirmRelearn ? (
          <button type="button" disabled={!isEngineer} onClick={() => setConfirmRelearn(true)} className={`${btn} w-fit border-amber-500/60 text-amber-200`}>
            Re-learn baseline…
          </button>
        ) : (
          <div className="flex items-center gap-2">
            <button type="button" disabled={relearn.isPending} onClick={() => relearn.mutate()} className={`${btn} border-amber-400 bg-amber-500/20 text-amber-100`}>
              Yes, discard and re-learn
            </button>
            <button type="button" onClick={() => setConfirmRelearn(false)} className="text-[11px] text-slate-400">Cancel</button>
          </div>
        )}
      </div>

      <div className="flex flex-col gap-1 border-t border-slate-800 pt-2">
        {!confirmDelete ? (
          <button
            type="button"
            disabled={!isAdmin}
            title={isAdmin ? undefined : 'Requires the admin role'}
            onClick={() => setConfirmDelete(true)}
            className={`${btn} w-fit border-red-500/50 text-red-200`}
          >
            Delete machine…
          </button>
        ) : (
          <div className="flex flex-col gap-1.5">
            <label className="flex items-center gap-2 text-[11px] text-slate-300">
              <input type="checkbox" checked={purge} onChange={(e) => setPurge(e.target.checked)} />
              Also delete its telemetry, risk history, alerts and work orders
            </label>
            <div className="flex items-center gap-2">
              <button type="button" disabled={remove.isPending} onClick={() => remove.mutate()} className={`${btn} border-red-400 bg-red-500/20 text-red-100`}>
                Delete {machine.machine_id}
              </button>
              <button type="button" onClick={() => setConfirmDelete(false)} className="text-[11px] text-slate-400">Cancel</button>
            </div>
            <p className="text-[10px] text-slate-500">A device that keeps sending data for this ID will register it again.</p>
          </div>
        )}
      </div>

      {!isEngineer && <p className="text-[11px] text-amber-300/90">View only: managing machines needs the engineer role.</p>}
      {message && (
        <p role="status" className={`text-[11px] ${message.ok ? 'text-emerald-300' : 'text-red-400'}`}>{message.text}</p>
      )}
    </div>
  )
}
