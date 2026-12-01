import type { DataSourceKind } from '../types/forge'

const SOURCE_STYLE: Record<string, string> = {
  simulated: 'bg-slate-700/60 border-slate-500/50 text-slate-200',
  replay: 'bg-purple-500/15 border-purple-400/40 text-purple-200',
  'real replay': 'bg-purple-500/15 border-purple-400/40 text-purple-200',
  'published synthetic': 'bg-amber-500/15 border-amber-400/40 text-amber-200',
  'live node': 'bg-cyan-500/15 border-cyan-400/40 text-cyan-200',
}

export function DataSourceBadge({ source }: { source: DataSourceKind | string }) {
  const style = SOURCE_STYLE[source] ?? SOURCE_STYLE.simulated
  const label = source === 'replay' ? 'real replay' : source === 'simulated' ? 'SIMULATED' : source
  return (
    <span
      data-testid="data-source-badge"
      className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium ${style}`}
    >
      {label}
    </span>
  )
}
