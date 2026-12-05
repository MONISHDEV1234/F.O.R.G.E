import type { NamurCode } from '../types/forge'

export const NAMUR_META: Record<NamurCode, { label: string; bg: string; border: string; text: string }> = {
  N: { label: 'Normal', bg: 'bg-emerald-500/15', border: 'border-emerald-500/40', text: 'text-emerald-300' },
  C: { label: 'Check Function', bg: 'bg-blue-500/15', border: 'border-blue-500/40', text: 'text-blue-300' },
  M: { label: 'Maintenance Req.', bg: 'bg-yellow-500/15', border: 'border-yellow-500/40', text: 'text-yellow-300' },
  O: { label: 'Out of Spec', bg: 'bg-orange-500/15', border: 'border-orange-500/40', text: 'text-orange-300' },
  F: { label: 'Failure', bg: 'bg-red-500/15', border: 'border-red-500/40', text: 'text-red-300' },
}

export function NamurBadge({ code, label }: { code: NamurCode; label?: string }) {
  const m = NAMUR_META[code] ?? NAMUR_META.C
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded border px-2 py-0.5 text-xs font-semibold ${m.bg} ${m.border} ${m.text}`}
    >
      <span className="font-mono">{code}</span>
      <span>· {label ?? m.label}</span>
    </span>
  )
}
