import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { fetchMachines, inferDataSource } from '../api/client'
import { BaselineCoverageBadge } from '../components/BaselineCoverageBadge'
import { DataSourceBadge } from '../components/DataSourceBadge'
import { NamurBadge } from '../components/NamurBadge'
import { useForgeStore } from '../store/useForgeStore'

export function FleetPage() {
  const setSelectedMachineId = useForgeStore((s) => s.setSelectedMachineId)
  const setSelectedPartId = useForgeStore((s) => s.setSelectedPartId)

  const { data: machines = [], isLoading, isError } = useQuery({
    queryKey: ['machines'],
    queryFn: fetchMachines,
    refetchInterval: 2_000,
  })

  if (isLoading) return <div className="text-sm text-slate-400">Loading fleet telemetry…</div>
  if (isError) return <div className="text-sm text-red-400">Failed to load machines from backend.</div>

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Fleet Health Overview</h1>
          <p className="text-sm text-slate-400">
            Per-machine, per-part unsupervised anomaly detection · NAMUR NE 107 · offline-first
          </p>
        </div>
        <span className="rounded border border-slate-800 bg-slate-900 px-3 py-1 text-xs text-slate-300">
          {machines.length} machine{machines.length === 1 ? '' : 's'} registered
        </span>
      </div>

      {machines.length === 0 ? (
        <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-400">
          No machines registered yet. Start the simulator or replay a dataset via <code>/api/ingest</code>.
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
          {machines.map((m) => {
            const src = inferDataSource(m)
            return (
              <div
                key={m.machine_id}
                className="flex flex-col justify-between gap-4 rounded-lg border border-slate-800 bg-slate-900/75 p-4 transition hover:border-slate-700"
              >
                <div className="flex flex-col gap-2">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <h2 className="font-semibold text-slate-100">{m.display_name || m.machine_id}</h2>
                      <p className="font-mono text-xs text-slate-400">{m.machine_id}</p>
                    </div>
                    <NamurBadge code={m.namur_code} label={m.namur_label} />
                  </div>

                  <div className="flex flex-wrap gap-1.5">
                    <DataSourceBadge source={src} />
                    <BaselineCoverageBadge coverage={m.baseline_coverage} />
                  </div>

                  <div className="mt-1 flex items-baseline justify-between rounded border border-slate-800 bg-slate-950/60 px-3 py-2">
                    <span className="text-xs text-slate-400">Overall Risk Index (0–100)</span>
                    <span className="font-mono text-xl font-bold text-slate-100">
                      {m.overall_risk.toFixed(1)}
                    </span>
                  </div>

                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {m.parts.map((p) => (
                      <Link
                        key={p.part_id}
                        to={`/machines/${encodeURIComponent(m.machine_id)}`}
                        onClick={() => {
                          setSelectedMachineId(m.machine_id)
                          setSelectedPartId(p.part_id)
                        }}
                        className="inline-flex items-center gap-1 rounded border border-slate-800 bg-slate-950/70 px-2 py-0.5 text-[11px] text-slate-300 hover:border-slate-600"
                      >
                        <span
                          className="h-2 w-2 rounded-full"
                          style={{ backgroundColor: p.namur_color }}
                        />
                        <span>{p.part_id}</span>
                        <span className="font-mono text-slate-400">{p.namur_code}</span>
                      </Link>
                    ))}
                  </div>
                </div>

                <Link
                  to={`/machines/${encodeURIComponent(m.machine_id)}`}
                  onClick={() => {
                    setSelectedMachineId(m.machine_id)
                    setSelectedPartId(m.parts[0]?.part_id ?? null)
                  }}
                  className="inline-flex items-center justify-center rounded-md border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/20"
                >
                  Open 3D Twin & Inspector →
                </Link>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
