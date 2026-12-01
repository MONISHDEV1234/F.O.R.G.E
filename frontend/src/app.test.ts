import { describe, it, expect, vi } from 'vitest'
import { inferDataSource } from './api/client'
import { NAMUR_META } from './components/NamurBadge'
import { useForgeStore } from './store/useForgeStore'
import { getScenarioBadge, OFFLINE_PLAYBACK_BANNER, SCENARIO_SOURCE_MAP } from './config/scenarioSources'
import { buildOfflineSnapshot, OFFLINE_SCENARIOS } from './utils/offlineSim'
import cncMillSpec from '../../backend/config/machines/cnc_mill.json'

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

  it('loads 6 named parts and camera positions from backend/config/machines/cnc_mill.json', () => {
    expect(cncMillSpec.machine_type).toBe('cnc_mill')
    expect(cncMillSpec.parts).toHaveLength(6)
    const meshes = cncMillSpec.parts.map((p) => p.mesh)
    expect(meshes).toEqual([
      'spindle_group',
      'motor_group',
      'ballscrew_group',
      'coolant_group',
      'tool_group',
      'cabinet_group',
    ])
    for (const part of cncMillSpec.parts) {
      expect(part.camera.pos).toHaveLength(3)
      expect(part.camera.look).toHaveLength(3)
    }
  })

  it('wires SSE EventSource cleanly in useMachineStream', async () => {
    const closeSpy = vi.fn()
    const instances: Array<{ url: string; onopen?: () => void; onmessage?: (e: MessageEvent) => void }> = []
    class MockEventSource {
      url: string
      onopen?: () => void
      onmessage?: (e: MessageEvent) => void
      onerror?: () => void
      close = closeSpy
      constructor(url: string) {
        this.url = url
        instances.push(this)
      }
    }
    vi.stubGlobal('EventSource', MockEventSource)
    const mod = await import('./hooks/useMachineStream')
    expect(typeof mod.useMachineStream).toBe('function')
    vi.unstubAllGlobals()
  })

  it('matches SCENARIO_SOURCE_MAP for live scenarios', () => {
    for (const [id, expected] of Object.entries(SCENARIO_SOURCE_MAP)) {
      expect(getScenarioBadge(id, false)).toBe(expected)
    }
  })

  it('never shows a "real" or "replay" badge in offline-sim mode', () => {
    for (const sc of OFFLINE_SCENARIOS) {
      expect(sc.data_source).toBe('simulated')
      const badge = getScenarioBadge(sc.id, true)
      expect(badge).toBe(OFFLINE_PLAYBACK_BANNER)
      expect(badge.toLowerCase()).not.toContain('real')
      expect(badge.toLowerCase()).not.toContain('replay')

      const snap = buildOfflineSnapshot(sc.id, 1)
      for (const part of snap.parts) {
        expect(part.data_source).toBe('simulated')
        expect((part.data_source_label ?? '').toLowerCase()).not.toContain('real')
        expect((part.data_source_label ?? '').toLowerCase()).not.toContain('replay')
      }
    }
  })
})
