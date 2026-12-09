import type { MachineSummary, NamurCode } from '../types/forge'

export const NAMUR_RANK: Record<NamurCode, number> = { N: 0, C: 1, M: 2, O: 3, F: 4 }

export type FleetFilter = 'all' | 'attention' | 'learning' | 'healthy'
export type FleetSort = 'worst' | 'name' | 'risk'

export function needsAttention(m: Pick<MachineSummary, 'namur_code'>): boolean {
  return NAMUR_RANK[m.namur_code] >= NAMUR_RANK.M
}

export function isLearning(m: Pick<MachineSummary, 'baseline_state'>): boolean {
  return m.baseline_state !== 'active'
}

export function filterAndSortMachines(
  machines: MachineSummary[],
  opts: { query?: string; filter?: FleetFilter; sort?: FleetSort },
): MachineSummary[] {
  const q = (opts.query ?? '').trim().toLowerCase()
  const filter = opts.filter ?? 'all'
  const out = machines.filter((m) => {
    if (q && !m.machine_id.toLowerCase().includes(q) && !(m.display_name ?? '').toLowerCase().includes(q)) return false
    if (filter === 'attention') return needsAttention(m)
    if (filter === 'learning') return isLearning(m)
    if (filter === 'healthy') return !isLearning(m) && m.namur_code === 'N'
    return true
  })
  const byName = (a: MachineSummary, b: MachineSummary) =>
    (a.display_name || a.machine_id).localeCompare(b.display_name || b.machine_id, undefined, { numeric: true })
  const sort = opts.sort ?? 'worst'
  return out.sort((a, b) => {
    if (sort === 'name') return byName(a, b)
    if (sort === 'risk') return b.overall_risk - a.overall_risk || byName(a, b)
    return NAMUR_RANK[b.namur_code] - NAMUR_RANK[a.namur_code] || b.overall_risk - a.overall_risk || byName(a, b)
  })
}

export interface FleetKpis {
  machines: number
  monitoring: number
  learning: number
  attention: number
  partsNotNormal: number
}

export function fleetKpis(machines: MachineSummary[]): FleetKpis {
  return {
    machines: machines.length,
    monitoring: machines.filter((m) => !isLearning(m)).length,
    learning: machines.filter(isLearning).length,
    attention: machines.filter(needsAttention).length,
    partsNotNormal: machines.reduce(
      (n, m) => n + (m.parts ?? []).filter((p) => NAMUR_RANK[p.namur_code] >= NAMUR_RANK.M).length,
      0,
    ),
  }
}

/** Seconds after which a machine with no new readings is shown as offline. */
export const STALE_AFTER_S = 30

/** Latest reading time across a machine's parts (unix s), or 0 if none since backend start. */
export function machineLastSeen(m: Pick<MachineSummary, 'parts'>): number {
  return Math.max(0, ...(m.parts ?? []).map((p) => p.last_ts ?? 0))
}

export function isStale(m: Pick<MachineSummary, 'parts'>, nowSeconds: number = Date.now() / 1000): boolean {
  const last = machineLastSeen(m)
  return last === 0 || nowSeconds - last > STALE_AFTER_S
}
