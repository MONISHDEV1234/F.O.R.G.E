import type { BaselineCoverage } from '../types/forge'

const COV_STYLE: Record<BaselineCoverage['status'], string> = {
  collecting: 'bg-blue-500/15 border-blue-400/40 text-blue-200',
  narrow: 'bg-amber-500/15 border-amber-400/40 text-amber-200',
  partial: 'bg-yellow-500/15 border-yellow-400/40 text-yellow-200',
  broad: 'bg-emerald-500/15 border-emerald-400/40 text-emerald-200',
}

export function BaselineCoverageBadge({
  coverage,
  showNote = false,
}: {
  coverage?: BaselineCoverage
  showNote?: boolean
}) {
  if (!coverage) return null
  return (
    <div className="flex flex-col gap-1">
      <span
        title={coverage.note}
        className={`inline-flex w-fit items-center gap-1.5 whitespace-nowrap rounded border px-2 py-0.5 text-[11px] font-medium ${COV_STYLE[coverage.status]}`}
      >
        <span>baseline: {coverage.status}</span>
        {coverage.train_windows > 0 && (
          <span className="opacity-75">({coverage.train_windows}w)</span>
        )}
      </span>
      {showNote && <p className="text-xs text-slate-400">{coverage.note}</p>}
    </div>
  )
}
