import { Line, LineChart, ResponsiveContainer, YAxis } from 'recharts'
import type { BaselineCoverage, DataSourceKind, PartHealth } from '../types/forge'
import { BaselineCoverageBadge } from './BaselineCoverageBadge'
import { DataSourceBadge } from './DataSourceBadge'
import { NamurBadge } from './NamurBadge'

interface PartInspectorPanelProps {
  part: PartHealth | null
  dataSource: DataSourceKind
  baselineCoverage?: BaselineCoverage
  riskHistory?: Array<{ t: string; risk: number }>
}

function RiskRingGauge({ risk, color }: { risk: number; color: string }) {
  const clamped = Math.min(100, Math.max(0, risk))
  const r = 26
  const circ = 2 * Math.PI * r
  const offset = circ * (1 - clamped / 100)
  return (
    <svg width="68" height="68" viewBox="0 0 68 68" className="shrink-0">
      <circle cx="34" cy="34" r={r} fill="none" stroke="#1e293b" strokeWidth="6" />
      <circle
        cx="34"
        cy="34"
        r={r}
        fill="none"
        stroke={color}
        strokeWidth="6"
        strokeDasharray={circ}
        strokeDashoffset={offset}
        strokeLinecap="round"
        transform="rotate(-90 34 34)"
      />
      <text
        x="34"
        y="38"
        textAnchor="middle"
        className="fill-slate-100 font-mono text-[13px] font-bold"
      >
        {clamped.toFixed(0)}
      </text>
    </svg>
  )
}

export function PartInspectorPanel({
  part,
  dataSource,
  baselineCoverage,
  riskHistory = [],
}: PartInspectorPanelProps) {
  if (!part) {
    return (
      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4 text-sm text-slate-400">
        All components are operating normally. Click any component on the 3D twin or ranked list to inspect its sensors and baseline.
      </div>
    )
  }

  const contributions = part.attribution?.contributions ?? []
  const partSource: string = part.data_source_label || part.data_source || dataSource
  const partCoverage = part.baseline_coverage ?? baselineCoverage
  const bands = part.baseline_bands ?? []

  return (
    <div
      data-testid="part-inspector-panel"
      data-part-id={part.part_id}
      data-namur={part.namur_code}
      className="flex flex-col gap-3 rounded-lg border border-slate-800 bg-slate-900/85 p-4"
    >
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-800 pb-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-100">{part.label}</h2>
          <p className="text-xs font-mono text-slate-400">{part.part_id}</p>
        </div>
        <NamurBadge code={part.namur_code} label={part.namur_label} />
      </div>

      <div className="flex flex-wrap gap-1.5">
        <DataSourceBadge source={partSource} />
        <BaselineCoverageBadge coverage={partCoverage} showNote />
        {part.sensor_health && (
          <span
            className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium ${
              part.sensor_health.healthy
                ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                : 'border-amber-500/40 bg-amber-500/10 text-amber-300'
            }`}
          >
            sensors: {part.sensor_health.healthy ? 'healthy' : 'degraded'}
          </span>
        )}
      </div>

      {/* Risk Gauge + Trend Sparkline */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="flex items-center gap-3 rounded-md border border-slate-800 bg-slate-950/60 p-3">
          <RiskRingGauge risk={part.risk_ema} color={part.namur_color} />
          <div className="min-w-0">
            <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
              Risk Index (0–100)
            </div>
            <div className="font-mono text-lg font-bold text-slate-100">
              {part.risk_ema.toFixed(1)}
            </div>
            <p className="text-[10px] text-slate-400">
              Severity index vs baseline (not a probability).
            </p>
          </div>
        </div>

        <div className="flex flex-col justify-between rounded-md border border-slate-800 bg-slate-950/60 p-3">
          <div className="flex items-center justify-between text-[11px] font-medium uppercase tracking-wider text-slate-400">
            <span>Trend Sparkline</span>
            <span className="font-mono text-slate-300">raw {part.risk_raw.toFixed(1)}</span>
          </div>
          <div className="h-12 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={riskHistory}>
                <YAxis domain={[0, 100]} hide />
                <Line
                  type="monotone"
                  dataKey="risk"
                  stroke={part.namur_color || '#22d3ee'}
                  strokeWidth={2}
                  dot={false}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Explanation + What to do */}
      <div className="rounded-md border border-slate-800 bg-slate-950/70 p-3 flex flex-col gap-2">
        {part.explanation && (
          <div>
            <div className="mb-0.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              Status Explanation · {part.explanation_source === 'local_llm' ? 'validated local LLM' : part.explanation_source === 'gemini' ? 'validated Gemini' : 'template'}
            </div>
            <p className="text-xs text-slate-200">{part.explanation}</p>
          </div>
        )}
        {part.recommendation && (
          <div className="border-t border-slate-800/80 pt-2">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-cyan-300">
              What to do
            </div>
            <p className="text-xs text-slate-200" data-testid="part-recommendation">
              {part.recommendation}
            </p>
          </div>
        )}
      </div>

      {part.fault_type_hint && (
        <div className="rounded-md border border-amber-500/30 bg-amber-500/5 p-2.5" data-testid="fault-type-hint">
          <div className="mb-0.5 text-[11px] font-semibold uppercase tracking-wider text-amber-300">
            Fault-type hint (experimental, trained on HUST labels)
          </div>
          <p className="text-xs text-slate-200">
            {part.fault_type_hint.label} · {(part.fault_type_hint.probability * 100).toFixed(1)}% model score
          </p>
        </div>
      )}

      {/* Features Deviating Most */}
      <div className="rounded-md border border-slate-800 bg-slate-950/60 p-3">
        <div className="mb-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
            Features Deviating Most
          </h3>
          <p className="text-[11px] text-slate-400">
            Z-score deviation from healthy baseline (not a fault-type diagnosis).
          </p>
        </div>

        {contributions.length === 0 ? (
          <p className="text-xs text-slate-500">
            {part.fitted ? 'Waiting for scored window…' : 'Collecting healthy baseline windows…'}
          </p>
        ) : (
          <div className="flex flex-col gap-2">
            {contributions.slice(0, 5).map((c) => (
              <div key={c.sensor} className="flex flex-col gap-1">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-mono text-slate-200">{c.sensor}</span>
                  <span className="font-mono text-slate-300">
                    {c.z_score >= 0 ? `+${c.z_score.toFixed(1)}σ` : `${c.z_score.toFixed(1)}σ`} ({c.share_pct.toFixed(0)}%)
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

      {/* Component Sensors & Baseline Bands */}
      <div>
        <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
          Component Sensors &amp; Baseline Band
        </h3>
        {bands.length > 0 ? (
          <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
            {bands.slice(0, 6).map((b) => (
              <div key={b.sensor} className="rounded border border-slate-800 bg-slate-950/50 px-2.5 py-1.5">
                <div className="flex items-center justify-between gap-1">
                  <span className="truncate text-[11px] text-slate-400">{b.sensor}</span>
                  <span
                    className={`font-mono text-[11px] ${
                      Math.abs(b.z_score) >= 3 ? 'text-amber-300' : 'text-slate-400'
                    }`}
                  >
                    {b.z_score >= 0 ? `+${b.z_score.toFixed(1)}σ` : `${b.z_score.toFixed(1)}σ`}
                  </span>
                </div>
                <div className="font-mono text-sm text-slate-100">{b.value.toFixed(3)}</div>
                <div className="text-[10px] font-mono text-slate-500">
                  baseline {b.mean.toFixed(2)} ± {(2 * b.std).toFixed(2)}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="grid grid-cols-2 gap-2">
            {Object.entries(part.sensors).slice(0, 6).map(([k, v]) => (
              <div key={k} className="rounded border border-slate-800 bg-slate-950/50 px-2.5 py-1.5">
                <div className="truncate text-[11px] text-slate-400">{k}</div>
                <div className="font-mono text-sm text-slate-100">{Number(v).toFixed(3)}</div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
