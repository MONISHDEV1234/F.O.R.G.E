import { describe, expect, it } from 'vitest'
import type { MachineSummary, NamurCode } from './types/forge'
import { filterAndSortMachines, fleetKpis, isStale, machineLastSeen } from './utils/fleet'

function m(id: string, code: NamurCode, risk: number, state = 'active', parts: NamurCode[] = []): MachineSummary {
  return {
    machine_id: id, machine_type: 'cnc_mill', display_name: id, baseline_state: state, baseline_pct: state === 'active' ? 100 : 40,
    overall_risk: risk, namur_code: code, namur_label: code,
    parts: parts.map((c, i) => ({ part_id: `p${i}`, namur_code: c }) as never),
  }
}

const fleet = [m('mill_10', 'N', 12), m('mill_2', 'O', 60, 'active', ['O', 'N']), m('lathe_1', 'C', 0, 'collecting'), m('mill_3', 'F', 90, 'active', ['F', 'M'])]

describe('fleet helpers', () => {
  it('sorts worst status first, then risk', () => {
    expect(filterAndSortMachines(fleet, {}).map((x) => x.machine_id)).toEqual(['mill_3', 'mill_2', 'lathe_1', 'mill_10'])
  })
  it('sorts names naturally', () => {
    expect(filterAndSortMachines(fleet, { sort: 'name' }).map((x) => x.machine_id)).toEqual(['lathe_1', 'mill_2', 'mill_3', 'mill_10'])
  })
  it('filters by attention, learning, healthy and search text', () => {
    expect(filterAndSortMachines(fleet, { filter: 'attention' }).map((x) => x.machine_id)).toEqual(['mill_3', 'mill_2'])
    expect(filterAndSortMachines(fleet, { filter: 'learning' }).map((x) => x.machine_id)).toEqual(['lathe_1'])
    expect(filterAndSortMachines(fleet, { filter: 'healthy' }).map((x) => x.machine_id)).toEqual(['mill_10'])
    expect(filterAndSortMachines(fleet, { query: 'LATHE' }).map((x) => x.machine_id)).toEqual(['lathe_1'])
  })
  it('does not mutate the input array', () => {
    const copy = [...fleet]
    filterAndSortMachines(fleet, { sort: 'risk' })
    expect(fleet).toEqual(copy)
  })
  it('computes KPIs', () => {
    expect(fleetKpis(fleet)).toEqual({ machines: 4, monitoring: 3, learning: 1, attention: 2, partsNotNormal: 3 })
  })
})

describe('staleness', () => {
  const withTs = (ts: number[]) => ({ parts: ts.map((t) => ({ last_ts: t }) as never) })
  it('uses the newest part reading', () => {
    expect(machineLastSeen(withTs([10, 50, 20]))).toBe(50)
    expect(machineLastSeen(withTs([]))).toBe(0)
  })
  it('flags machines with no or old data', () => {
    expect(isStale(withTs([0]), 1000)).toBe(true)
    expect(isStale(withTs([990]), 1000)).toBe(false)
    expect(isStale(withTs([900]), 1000)).toBe(true)
  })
})
