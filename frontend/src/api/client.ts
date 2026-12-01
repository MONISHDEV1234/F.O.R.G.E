import type {
  AlertRecord,
  DataSourceKind,
  MachineSummary,
  ReplayFileItem,
  ScenarioDef,
} from '../types/forge'

export const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`
}

export interface HealthStatus {
  status: string
  version: string
  uptime_s: number
  python: string
  db_ok: boolean
  local_llm_loaded: boolean
  gemini_configured: boolean
}

export async function fetchHealth(): Promise<HealthStatus> {
  const url = apiUrl('/api/health')
  const res = await fetch(url)
  if (!res.ok) throw new Error(`GET ${url} failed (${res.status})`)
  return res.json()
}

export async function fetchMachines(): Promise<MachineSummary[]> {
  const res = await fetch(apiUrl('/api/machines'))
  if (!res.ok) throw new Error(`GET /api/machines failed (${res.status})`)
  const data = await res.json()
  return data.machines ?? []
}

export async function fetchMachine(machineId: string): Promise<MachineSummary> {
  const res = await fetch(`/api/machines/${encodeURIComponent(machineId)}`)
  if (!res.ok) throw new Error(`GET /api/machines/${machineId} failed (${res.status})`)
  return res.json()
}

export async function fetchAlerts(limit = 50): Promise<AlertRecord[]> {
  const res = await fetch(`/api/alerts?limit=${limit}`)
  if (!res.ok) throw new Error(`GET /api/alerts failed (${res.status})`)
  const data = await res.json()
  return data.alerts ?? []
}

export async function fetchScenarios(): Promise<{
  active_scenario: string
  hust_ready: boolean
  mafaulda_ready: boolean
  ai4i_ready: boolean
  scenarios: ScenarioDef[]
}> {
  const res = await fetch('/api/stream/scenarios')
  if (!res.ok) throw new Error(`GET /api/stream/scenarios failed (${res.status})`)
  return res.json()
}

export async function triggerScenario(
  scenarioId: string,
): Promise<{ status: string; scenario: string; data_source: string; target_part: string | null }> {
  const res = await fetch(`/api/stream/scenario/${encodeURIComponent(scenarioId)}`, { method: 'POST' })
  if (!res.ok) throw new Error(`POST /api/stream/scenario/${scenarioId} failed (${res.status})`)
  return res.json()
}

export async function triggerReplayPreset(
  preset: 'nominal' | 'inner' | 'outer' | 'ball',
): Promise<{ machine_id: string; part_id: string; file: string; preset: string }> {
  const res = await fetch(`/api/stream/replay/${preset}`, { method: 'POST' })
  if (!res.ok) throw new Error(`POST /api/stream/replay/${preset} failed (${res.status})`)
  return res.json()
}

export async function triggerReplayFile(
  fileName: string,
): Promise<{ machine_id: string; part_id: string; file: string; preset: string }> {
  const res = await fetch(`/api/stream/replay/file/${encodeURIComponent(fileName)}`, { method: 'POST' })
  if (!res.ok) throw new Error(`POST /api/stream/replay/file/${fileName} failed (${res.status})`)
  return res.json()
}

export async function stopReplay(): Promise<void> {
  const res = await fetch('/api/stream/replay/stop', { method: 'POST' })
  if (!res.ok) throw new Error(`POST /api/stream/replay/stop failed (${res.status})`)
}

export async function fetchReplayFiles(): Promise<ReplayFileItem[]> {
  const res = await fetch('/api/stream/replay/files')
  if (!res.ok) return []
  const data = await res.json()
  return data.files ?? []
}

export async function setSimulatorOverrides(
  machineId: string,
  overrides: Record<string, number>,
): Promise<void> {
  const res = await fetch('/api/admin/simulator/override', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ machine_id: machineId, overrides }),
  })
  if (!res.ok) throw new Error(`POST /api/admin/simulator/override failed (${res.status})`)
}

export async function clearSimulatorOverrides(machineId: string): Promise<void> {
  const res = await fetch(`/api/admin/simulator/clear?machine_id=${encodeURIComponent(machineId)}`, {
    method: 'POST',
  })
  if (!res.ok) throw new Error(`POST /api/admin/simulator/clear failed (${res.status})`)
}

export function inferDataSource(machine: Pick<MachineSummary, 'machine_id' | 'parts'>): DataSourceKind {
  const id = machine.machine_id.toLowerCase()
  if (id.includes('replay') || id.includes('hust') || id.includes('ai4i')) {
    return 'replay'
  }
  if (id.includes('edge') || id.includes('live') || id.includes('esp32')) {
    return 'live node'
  }
  const sources = new Set((machine.parts ?? []).map((p) => p.data_source_label ?? p.data_source))
  if (sources.has('real replay') || sources.has('replay') || sources.has('hust_bearing')) {
    return 'replay'
  }
  if (sources.has('published synthetic')) {
    return 'published synthetic'
  }
  return 'simulated'
}
