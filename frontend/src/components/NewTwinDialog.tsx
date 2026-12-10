import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { createTwin, fetchTwinTypes } from '../api/client'
import { useForgeStore } from '../store/useForgeStore'

/** Pick a machine model to digital-twin. Creating it registers the machine and starts the simulation on that model. */
export function NewTwinDialog({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const setSelectedMachineId = useForgeStore((s) => s.setSelectedMachineId)
  const setSelectedPartId = useForgeStore((s) => s.setSelectedPartId)
  const { data: types = [], isLoading, isError } = useQuery({ queryKey: ['twin-types'], queryFn: fetchTwinTypes })
  const [choice, setChoice] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [error, setError] = useState<string | null>(null)

  const create = useMutation({
    mutationFn: () => createTwin(choice as string, name.trim() || undefined),
    onSuccess: (m) => {
      void qc.invalidateQueries({ queryKey: ['machines'] })
      setSelectedMachineId(m.machine_id)
      setSelectedPartId(null)
      onClose()
      navigate(`/machines/${encodeURIComponent(m.machine_id)}`)
    },
    onError: (e) => setError(e instanceof Error ? e.message : 'Could not create the twin'),
  })

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Create digital twin"
      data-testid="new-twin-dialog"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
      onClick={onClose}
    >
      <div className="uk-panel uk-glass w-full max-w-2xl p-5" onClick={(e) => e.stopPropagation()}>
        <div className="mb-1 flex items-start justify-between gap-3">
          <h2 className="text-lg font-bold text-slate-100">Create a digital twin</h2>
          <button type="button" onClick={onClose} aria-label="Close" className="text-slate-400 hover:text-slate-100">
            ✕
          </button>
        </div>
        <p className="mb-4 text-sm text-slate-400">
          Choose the machine to replicate. Its 3D model, parts, simulated sensor data, alerts and scenarios all run on that model.
        </p>

        {isLoading && <p className="text-sm text-slate-400">Loading models…</p>}
        {isError && <p className="text-sm text-red-400">Could not load the machine models.</p>}

        <div className="grid gap-3 sm:grid-cols-2">
          {types.map((t) => {
            const active = choice === t.machine_type
            return (
              <button
                key={t.machine_type}
                type="button"
                data-testid={`twin-choice-${t.machine_type}`}
                aria-pressed={active}
                onClick={() => setChoice(t.machine_type)}
                className={`flex flex-col gap-2 rounded-lg border p-3 text-left transition ${
                  active ? 'border-slate-200 bg-white/10' : 'border-slate-700 bg-black/30 hover:border-slate-500'
                }`}
              >
                <span className="font-semibold text-slate-100">{t.label}</span>
                <span className="text-xs text-slate-400">{t.blurb}</span>
                <span className="flex flex-wrap gap-1">
                  {t.parts.map((p) => (
                    <span key={p} className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-300">
                      {p}
                    </span>
                  ))}
                </span>
              </button>
            )
          })}
        </div>

        <label className="mt-4 flex flex-col gap-1 text-xs text-slate-400">
          Name (optional)
          <input
            value={name}
            maxLength={80}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Demo cell"
            className="rounded border border-slate-700 bg-black/40 px-3 py-1.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-slate-300 focus:outline-none"
          />
        </label>

        {error && <p className="mt-3 text-sm text-red-400">{error}</p>}

        <div className="mt-4 flex justify-end gap-2">
          <button type="button" onClick={onClose} className="rounded border border-slate-700 px-3 py-1.5 text-sm text-slate-300 hover:border-slate-500">
            Cancel
          </button>
          <button
            type="button"
            data-testid="create-twin"
            disabled={!choice || create.isPending}
            onClick={() => {
              setError(null)
              create.mutate()
            }}
            className="rounded border border-slate-200 bg-white/15 px-4 py-1.5 text-sm font-semibold text-slate-50 hover:bg-white/25"
          >
            {create.isPending ? 'Starting…' : 'Start digital twin'}
          </button>
        </div>
      </div>
    </div>
  )
}
