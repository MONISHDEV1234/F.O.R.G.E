import type { NamurCode, PartHealth } from '../types/forge'

const NAMUR_SEVERITY: Record<NamurCode, number> = {
  F: 4,
  O: 3,
  M: 2,
  C: 1,
  N: 0,
}

export function sortPartsWorstFirst(parts: PartHealth[]): PartHealth[] {
  return [...parts].sort((a, b) => {
    const sevDiff = (NAMUR_SEVERITY[b.namur_code] ?? 0) - (NAMUR_SEVERITY[a.namur_code] ?? 0)
    if (sevDiff !== 0) return sevDiff
    return b.risk_ema - a.risk_ema
  })
}

export function buildStatusHeadline(parts: PartHealth[], baselineState: string): string {
  const ranked = sortPartsWorstFirst(parts)
  const worst = ranked[0]
  // A replayed part is scored while the rest of the machine is still learning: an alarm
  // on it must not be hidden behind the warmup message.
  const alarming = worst && worst.namur_code !== 'N' && worst.namur_code !== 'C'
  if (baselineState === 'collecting' && !alarming) {
    return 'Collecting healthy baseline windows across all components…'
  }
  const unlearned = parts.filter((p) => p.operating_state === 'unlearned').length
  if (!alarming && unlearned > 0) {
    return `New operating point: ${unlearned} of ${parts.length} components not scored until it is learned.`
  }
  if (!worst || worst.namur_code === 'N' || worst.namur_code === 'C') {
    return 'All components normal.'
  }
  const attr = worst.attribution
  if (attr) {
    const absZ = Math.abs(attr.top_z).toFixed(1)
    const dir = attr.top_z >= 0 ? 'above' : 'below'
    return `${worst.label}: ${worst.namur_label}. ${attr.top_sensor} ${absZ}σ ${dir} baseline.`
  }
  return `${worst.label}: ${worst.namur_label} (Risk Index ${worst.risk_ema.toFixed(0)}/100).`
}
