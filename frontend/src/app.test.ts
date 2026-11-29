import { describe, it, expect } from 'vitest'
import { inferDataSource } from './api/client'
import { NAMUR_META } from './components/NamurBadge'
import { useForgeStore } from './store/useForgeStore'

describe('Phase 4 frontend unit tests', () => {
  it('infers data source badge accurately for simulated, replay, and live node', () => {
    expect(
      inferDataSource({
        machine_id: 'cnc_mill_01',
        parts: [{ data_source: 'simulated' } as never],
      }),
    ).toBe('simulated')

    expect(
      inferDataSource({
        machine_id: 'hust_6206_replay',
        parts: [{ data_source: 'hust_bearing' } as never],
      }),
    ).toBe('replay')

    expect(
      inferDataSource({
        machine_id: 'edge_node_esp32',
        parts: [{ data_source: 'simulated' } as never],
      }),
    ).toBe('live node')
  })

  it('defines all five NAMUR NE 107 codes', () => {
    expect(Object.keys(NAMUR_META).sort()).toEqual(['C', 'F', 'M', 'N', 'O'])
  })

  it('updates selected machine and part in Zustand store', () => {
    const store = useForgeStore.getState()
    store.setSelectedMachineId('cnc_mill_02')
    store.setSelectedPartId('drive_motor')
    expect(useForgeStore.getState().selectedMachineId).toBe('cnc_mill_02')
    expect(useForgeStore.getState().selectedPartId).toBe('drive_motor')
  })
})
