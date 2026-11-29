import type { BaselineCoverage, DataSourceKind, PartHealth } from '../types/forge'
import { BaselineCoverageBadge } from './BaselineCoverageBadge'
import { DataSourceBadge } from './DataSourceBadge'
import { NamurBadge } from './NamurBadge'

interface PartInspectorPanelProps {
  part: PartHealth | null
  dataSource: DataSourceKind
  baselineCoverage?: BaselineCoverage
}

export function PartInspectorPanel({
  part,
  dataSource,
  baselineCoverage,
}: PartInspectorPanelProps) {
  if (!part) {
    return (
      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4 text-sm text-slate-400">
        Click any part on the 3D twin to inspect its health, risk index, and feature attribution.
      </div>
    )
  }

  const contributions = part.attribution?.contributions ?? []
  const partSource: DataSourceKind =
    part.data_source === 'replay' || part.data_source === 'live node' ? part.data_source : dataSource

  return (
    <div
      data-testid="part-inspector-panel"
      data-part-id={part.part_id}
      data-namur={part.namur_code}
      className="flex flex-col gap-4 rounded-lg border border-slate-800 bg-slate-900/80 p-4"
    >
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-800 pb-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-100">{part.label}</h2>
          <p className="text-xs font-mono text-slate-400">{part.part_id}</p>
        </div>
        <NamurBadge code={part.namur_code} label={part.namur_label} />
      </div>

      <div className="flex flex-wrap gap-2">
        <DataSourceBadge source={partSource} />
        <BaselineCoverageBadge coverage={baselineCoverage} showNote />
        {part.sensor_health && (
          <span
            className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${
              part.sensor_health.healthy
                ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                : 'border-amber-500/40 bg-amber-500/10 text-amber-300'
            }`}
          >
            sensors: {part.sensor_health.healthy ? 'healthy' : 'degraded'}
          </span>
        )}
      </div>

      {/* Template Explanation */}
      {part.explanation && (
        <div className="rounded-md border border-slate-800 bg-slate-950/70 p-3">
          <div className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
            Template Explanation
          </div>
          <p className="text-xs text-slate-200">{part.explanation}</p>
        </div>
      )}

      {/* Risk Index */}
      <div className="rounded-md border border-slate-800 bg-slate-950/60 p-3">
        <div className="flex items-baseline justify-between">
          <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
            Risk Index (0–100)
          </span>
          <span className="text-2xl font-bold font-mono text-slate-100">
            {part.risk_ema.toFixed(1)}
          </span>
        </div>
        <div className="mt-2 h-2 w-full overflow-hidden rounded-full bg-slate-800">
          <div
            className="h-full transition-all duration-300"
            style={{
              width: `${Math.min(100, Math.max(0, part.risk_ema))}%`,
              backgroundColor: part.namur_color,
            }}
          />
        </div>
        <p className="mt-1.5 text-[11px] text-slate-400">
          Heuristic severity index relative to healthy baseline (not a failure probability).
          Raw: {part.risk_raw.toFixed(1)} · Windows: {part.baseline_windows}
        </p>
      </div>

      {/* Z-score Attribution */}
      <div className="rounded-md border border-slate-800 bg-slate-950/60 p-3">
        <div className="mb-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Z-Score Attribution — Features Deviating Most
          </h3>
          <p className="text-[11px] text-slate-400">
            Reports which features deviate most from the healthy baseline (not a fault-type classifier).
          </p>
        </div>

        {contributions.length === 0 ? (
          <p className="text-xs text-slate-500">
            {part.fitted ? 'Waiting for scored window…' : 'Collecting healthy baseline windows…'}
          </p>
        ) : (
          <div className="flex flex-col gap-2">
            {contributions.map((c) => (
              <div key={c.sensor} className="flex flex-col gap-1">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-mono text-slate-200">{c.sensor}</span>
                  <span className="font-mono text-slate-300">
                    z={c.z_score >= 0 ? `+${c.z_score.toFixed(2)}` : c.z_score.toFixed(2)} ({c.direction},{' '}
                    {c.share_pct.toFixed(0)}%)
                  </span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded bg-slate-800">
                  <div
                    className="h-full bg-cyan-400/80"
                    style={{ width: `${Math.min(100, Math.max(4, c.share_pct))}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Live Sensors */}
      <div>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
          Latest Channels
        </h3>
        <div className="grid grid-cols-2 gap-2">
          {Object.entries(part.sensors).map(([k, v]) => (
            <div key={k} className="rounded border border-slate-800 bg-slate-950/50 px-2.5 py-1.5">
              <div className="truncate text-[11px] text-slate-400">{k}</div>
              <div className="font-mono text-sm text-slate-100">{Number(v).toFixed(3)}</div>
            </div>
          ))}
        </div>
      </div>

      <p className="text-[11px] text-slate-500 border-t border-slate-800 pt-2">
        Note: Parts other than the HUST-driven spindle bearing use simulated data.
      </p>
    </div>
  )
}
