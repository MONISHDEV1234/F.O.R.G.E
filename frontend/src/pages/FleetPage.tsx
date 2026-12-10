import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { fetchAlertSummary, fetchMachines, inferDataSource, modelLabel } from '../api/client'
import { BaselineCoverageBadge } from '../components/BaselineCoverageBadge'
import { formatOperatingPoint } from '../components/OperatingPointBanner'
import { NewTwinDialog } from '../components/NewTwinDialog'
import { useHasRole } from '../store/useAuthStore'
import { DataSourceBadge } from '../components/DataSourceBadge'
import { NamurBadge } from '../components/NamurBadge'
import { useForgeStore } from '../store/useForgeStore'
import type { MachineSummary } from '../types/forge'
import { type FleetFilter, type FleetSort, filterAndSortMachines, fleetKpis, isLearning, isStale, machineLastSeen } from '../utils/fleet'
import { timeAgo } from '../utils/time'

const FILTERS: Array<{ id: FleetFilter; label: string }> = [
  { id: 'all', label: 'All' },
  { id: 'attention', label: 'Needs attention' },
  { id: 'learning', label: 'Learning baseline' },
  { id: 'healthy', label: 'Healthy' },
]

function Kpi({ label, value, tone = 'text-slate-100', hint }: { label: string; value: number | string; tone?: string; hint?: string }) {
  return (
    <div className="uk-panel flex flex-col gap-0.5 px-4 py-3" title={hint}>
      <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">{label}</span>
      <span className={`font-mono text-2xl font-bold ${tone}`}>{value}</span>
    </div>
  )
}

function riskBarColor(risk: number): string {
  if (risk >= 80) return 'bg-red-500'
  if (risk >= 55) return 'bg-orange-500'
  if (risk >= 35) return 'bg-yellow-500'
  return 'bg-emerald-500'
}

function MachineCard({ m, openAlerts }: { m: MachineSummary; openAlerts: number }) {
  const setSelectedMachineId = useForgeStore((s) => s.setSelectedMachineId)
  const setSelectedPartId = useForgeStore((s) => s.setSelectedPartId)
  const learning = isLearning(m)
  const stale = isStale(m)
  const lastSeen = machineLastSeen(m)
  const href = `/machines/${encodeURIComponent(m.machine_id)}`
  const open = (partId: string | null) => {
    setSelectedMachineId(m.machine_id)
    setSelectedPartId(partId)
  }

  return (
    <article
      data-testid={`machine-card-${m.machine_id}`}
      className="uk-panel flex flex-col gap-3 p-4 transition hover:border-sky-500/50"
    >
      <header className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="truncate font-semibold text-slate-100">{m.display_name || m.machine_id}</h2>
          <p className="truncate font-mono text-xs text-slate-400">
            {m.machine_id} · {modelLabel(m.machine_type)}
          </p>
        </div>
        <NamurBadge code={m.namur_code} label={m.namur_label} />
      </header>

      <div className="flex flex-wrap gap-1.5">
        <DataSourceBadge source={inferDataSource(m)} />
        <BaselineCoverageBadge coverage={m.baseline_coverage} />
        {openAlerts > 0 && (
          <Link
            to="/alerts"
            className="inline-flex items-center rounded border border-orange-500/50 bg-orange-500/10 px-2 py-0.5 text-[11px] font-semibold text-orange-200 hover:bg-orange-500/20"
          >
            {openAlerts} open alert{openAlerts === 1 ? '' : 's'}
          </Link>
        )}
      </div>

      {stale ? (
        <div data-testid="machine-offline" className="rounded border border-slate-700 bg-slate-900/60 px-3 py-2 text-xs text-slate-400">
          <span className="mr-1.5 inline-block h-2 w-2 rounded-full bg-slate-500 align-middle" />
          {lastSeen === 0
            ? 'Offline — no data received since the backend started'
            : `Offline — last reading ${timeAgo(lastSeen)}`}
        </div>
      ) : learning ? (
        <div className="flex flex-col gap-1 rounded border border-blue-500/30 bg-blue-500/5 px-3 py-2">
          <div className="flex items-baseline justify-between text-xs text-blue-200">
            <span>Learning healthy baseline</span>
            <span className="font-mono">{m.baseline_pct.toFixed(0)}%</span>
          </div>
          <div className="h-1.5 overflow-hidden rounded bg-slate-800" role="progressbar" aria-valuenow={Math.round(m.baseline_pct)} aria-valuemin={0} aria-valuemax={100}>
            <div className="h-full bg-blue-400 transition-all" style={{ width: `${m.baseline_pct}%` }} />
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-1 rounded border border-slate-800 bg-slate-950/60 px-3 py-2">
          <div className="flex items-baseline justify-between">
            <span className="text-xs text-slate-400">Overall risk index</span>
            <span className="font-mono text-xl font-bold text-slate-100">{m.overall_risk.toFixed(1)}</span>
          </div>
          <div className="h-1.5 overflow-hidden rounded bg-slate-800" aria-hidden>
            <div className={`h-full transition-all ${riskBarColor(m.overall_risk)}`} style={{ width: `${Math.min(100, m.overall_risk)}%` }} />
          </div>
        </div>
      )}

      {!stale && !learning && (m.operating_unlearned_parts?.length ?? 0) > 0 && (
        <p className="rounded border border-blue-500/30 bg-blue-500/5 px-3 py-1.5 text-[11px] text-blue-200">
          New operating point{m.operating_point ? ` (${formatOperatingPoint(m.operating_point)})` : ''}:{' '}
          {m.operating_unlearned_parts!.length} part{m.operating_unlearned_parts!.length === 1 ? '' : 's'} waiting to learn it
        </p>
      )}

      <div className="flex flex-wrap gap-1.5">
        {m.parts.map((p) => (
          <Link
            key={p.part_id}
            to={href}
            onClick={() => open(p.part_id)}
            title={`${p.label}: ${p.namur_label} (risk ${p.risk_ema.toFixed(0)})`}
            className="inline-flex items-center gap-1 rounded border border-slate-800 bg-slate-950/70 px-2 py-0.5 text-[11px] text-slate-300 hover:border-slate-600"
          >
            <span className="h-2 w-2 rounded-full" style={{ backgroundColor: p.namur_color }} />
            <span>{p.label}</span>
            <span className="font-mono text-slate-500">{p.namur_code}</span>
          </Link>
        ))}
      </div>

      <Link
        to={href}
        onClick={() => open(m.parts[0]?.part_id ?? null)}
        className="mt-auto inline-flex items-center justify-center rounded-md border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/20"
      >
        Open 3D twin &amp; inspector →
      </Link>
    </article>
  )
}

export function FleetPage() {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState<FleetFilter>('all')
  const [sort, setSort] = useState<FleetSort>('worst')
  const [twinOpen, setTwinOpen] = useState(false)
  const canCreate = useHasRole('engineer')

  const { data: machines = [], isLoading, isError, error } = useQuery({
    queryKey: ['machines'],
    queryFn: fetchMachines,
    refetchInterval: 2_000,
  })
  const { data: alertSummary } = useQuery({ queryKey: ['alert-summary'], queryFn: fetchAlertSummary, refetchInterval: 5_000 })

  const kpis = useMemo(() => fleetKpis(machines), [machines])
  const visible = useMemo(() => filterAndSortMachines(machines, { query, filter, sort }), [machines, query, filter, sort])

  if (isLoading) return <div className="text-sm text-slate-400">Loading fleet telemetry…</div>
  if (isError) {
    return (
      <div className="text-sm text-red-400">
        Failed to load machines from backend{error instanceof Error ? `: ${error.message}` : '.'}
      </div>
    )
  }

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-100">Fleet health</h1>
          <p className="text-sm text-slate-400">
            Per-machine, per-part unsupervised anomaly detection · NAMUR NE 107 · offline-first
          </p>
        </div>
        {canCreate && (
          <button
            type="button"
            data-testid="new-twin"
            onClick={() => setTwinOpen(true)}
            className="rounded-md border border-slate-300/60 bg-white/10 px-4 py-2 text-sm font-semibold text-slate-100 hover:bg-white/20"
          >
            + New digital twin
          </button>
        )}
      </div>
      {twinOpen && <NewTwinDialog onClose={() => setTwinOpen(false)} />}

      <div data-testid="fleet-kpis" className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <Kpi label="Machines" value={kpis.machines} />
        <Kpi label="Monitoring" value={kpis.monitoring} tone="text-emerald-300" hint="Baseline learned, scoring live" />
        <Kpi label="Learning" value={kpis.learning} tone="text-blue-300" hint="Still collecting a healthy baseline" />
        <Kpi label="Need attention" value={kpis.attention} tone={kpis.attention ? 'text-orange-300' : 'text-slate-100'} hint="Machine status M, O or F" />
        <Kpi label="Open alerts" value={alertSummary?.open ?? '—'} tone={alertSummary?.open ? 'text-orange-300' : 'text-slate-100'} />
      </div>

      {machines.length === 0 ? (
        <div className="uk-panel p-8 text-center text-sm text-slate-400">
          No machines registered yet. Start the built-in simulator (<code>FORGE_SIMULATOR=1</code>) or send data to{' '}
          <code>POST /api/ingest</code> — e.g. <code>python edge/edge_node_sim.py --machine my_lathe_01</code>.
        </div>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search machines…"
              aria-label="Search machines"
              className="w-56 rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 placeholder:text-slate-500 focus:border-sky-400 focus:outline-none"
            />
            <div role="group" aria-label="Filter machines" className="flex flex-wrap gap-1.5">
              {FILTERS.map((f) => (
                <button
                  key={f.id}
                  type="button"
                  aria-pressed={filter === f.id}
                  onClick={() => setFilter(f.id)}
                  className={`rounded-full border px-3 py-1 text-xs ${filter === f.id ? 'border-sky-400 bg-sky-500/15 text-sky-200' : 'border-slate-700 text-slate-400 hover:text-slate-200'}`}
                >
                  {f.label}
                </button>
              ))}
            </div>
            <label className="ml-auto flex items-center gap-2 text-xs text-slate-400">
              Sort
              <select
                value={sort}
                onChange={(e) => setSort(e.target.value as FleetSort)}
                className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-100"
              >
                <option value="worst">Worst status first</option>
                <option value="risk">Highest risk</option>
                <option value="name">Name</option>
              </select>
            </label>
          </div>

          {visible.length === 0 ? (
            <p className="uk-panel p-6 text-center text-sm text-slate-400">No machines match these filters.</p>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
              {visible.map((m) => (
                <MachineCard key={m.machine_id} m={m} openAlerts={alertSummary?.by_machine[m.machine_id]?.open ?? 0} />
              ))}
            </div>
          )}
        </>
      )}
    </div>
  )
}
