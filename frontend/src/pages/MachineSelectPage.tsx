import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { createTwin, fetchMachines, fetchTwinTypes } from '../api/client'
import { splashRemainingMs } from '../components/SplashScreen'
import { useForgeStore } from '../store/useForgeStore'

const PICTURES: Record<string, string> = {
  cnc_mill: '/machines/compact_mill.png',
  machining_center_5ax: '/machines/machining_center_5ax.png',
}

/** Landing screen: pick which machine to run. The choice opens that machine's simulation. */
export function MachineSelectPage() {
  const navigate = useNavigate()
  const setSelectedMachineId = useForgeStore((s) => s.setSelectedMachineId)
  const setSelectedPartId = useForgeStore((s) => s.setSelectedPartId)
  const { data: types = [], isLoading, isError } = useQuery({ queryKey: ['twin-types'], queryFn: fetchTwinTypes })
  const [busy, setBusy] = useState<string | null>(null)
  const [delay] = useState(() => splashRemainingMs())
  const [error, setError] = useState<string | null>(null)

  const start = async (machineType: string) => {
    setBusy(machineType)
    setError(null)
    try {
      const machines = await fetchMachines()
      const ofType = machines.filter((m) => m.machine_type === machineType)
      // Reuse the machine already simulating this model; create one only the first time.
      const existing = ofType.find((m) => m.machine_id === 'cnc_mill_01') ?? ofType[0]
      const target = existing ?? (await createTwin(machineType))
      setSelectedMachineId(target.machine_id)
      setSelectedPartId(null)
      navigate(`/machines/${encodeURIComponent(target.machine_id)}`)
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not start the simulation')
      setBusy(null)
    }
  }

  return (
    <div
      data-testid="machine-select"
      className="forge-rise mx-auto flex w-full max-w-6xl flex-col gap-6 py-6"
      style={{ animationDelay: `${delay}ms` }}
    >
      <div className="text-center">
        <h1 className="text-3xl font-bold tracking-wide text-slate-100">Choose a machine</h1>
        <p className="mt-1 text-sm text-slate-400">
          Pick the machine to digitally twin. Its parts, live simulation, alerts and scenarios all run on that machine.
        </p>
      </div>

      {isLoading && <p className="text-center text-sm text-slate-400">Loading machines…</p>}
      {isError && <p className="text-center text-sm text-red-400">Could not reach the backend.</p>}
      {error && <p className="text-center text-sm text-red-400">{error}</p>}

      <div className="grid gap-6 md:grid-cols-2">
        {types.map((t, i) => (
          <button
            key={t.machine_type}
            type="button"
            data-testid={`select-${t.machine_type}`}
            disabled={busy !== null}
            style={{ animationDelay: `${delay + 150 + i * 150}ms` }}
            onClick={() => void start(t.machine_type)}
            className="forge-rise uk-panel uk-glass group flex flex-col overflow-hidden text-left transition hover:border-slate-300/60 disabled:opacity-60"
          >
            <div className="aspect-[2/1] w-full overflow-hidden bg-black">
              <img
                src={PICTURES[t.machine_type]}
                alt={t.label}
                className="h-full w-full object-cover transition duration-500 group-hover:scale-105"
                draggable={false}
              />
            </div>
            <div className="flex flex-col gap-2 p-4">
              <span className="text-xl font-semibold text-slate-100">{t.label}</span>
              <span className="text-sm text-slate-400">{t.blurb}</span>
              <span className="flex flex-wrap gap-1">
                {t.parts.map((p) => (
                  <span key={p} className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-300">
                    {p}
                  </span>
                ))}
              </span>
              <span className="mt-1 inline-flex w-fit items-center rounded border border-slate-300/60 bg-white/10 px-4 py-1.5 text-sm font-semibold text-slate-100 group-hover:bg-white/20">
                {busy === t.machine_type ? 'Starting…' : 'Start simulation →'}
              </span>
            </div>
          </button>
        ))}
      </div>
    </div>
  )
}
