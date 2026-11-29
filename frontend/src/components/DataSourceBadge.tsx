import type { DataSourceKind } from '../types/forge'

const SOURCE_STYLE: Record<DataSourceKind, string> = {
  simulated: 'bg-slate-700/60 border-slate-500/50 text-slate-200',
  replay: 'bg-purple-500/15 border-purple-400/40 text-purple-200',
  'live node': 'bg-cyan-500/15 border-cyan-400/40 text-cyan-200',
}

export function DataSourceBadge({ source }: { source: DataSourceKind }) {
  return (
    <span className={`inline-flex items-center rounded border px-2 py-0.5 text-xs font-medium ${SOURCE_STYLE[source]}`}>
      data source: {source}
    </span>
  )
}
