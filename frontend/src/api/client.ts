import type {
  AlertPage,
  AlertRecord,
  AlertStatus,
  AlertSummary,
  WorkOrder,
  WorkOrderPriority,
  WorkOrderStatus,
  ChannelInfo,
  RiskHistory,
  TelemetryHistory,
  DataSourceKind,
  MachineSummary,
  ReplayFileItem,
  ScenarioDef,
} from '../types/forge'

import { useAuthStore, type Role } from '../store/useAuthStore'

export const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

export function apiUrl(path: string): string {
  return `${API_BASE}${path}`
}

export class ApiError extends Error {
  status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function errorDetail(res: Response): Promise<string> {
  try {
    const body = await res.clone().json()
    if (typeof body?.detail === 'string') return body.detail
  } catch {
    // not JSON
  }
  return res.statusText || `HTTP ${res.status}`
}

/**
 * fetch() against the backend: prefixes API_BASE, attaches the Bearer token when logged in,
 * and drops the session on 401 so the app falls back to the login screen.
 */
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const token = useAuthStore.getState().token
  const headers = new Headers(init.headers)
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (init.body && !headers.has('Content-Type')) headers.set('Content-Type', 'application/json')
  const res = await fetch(apiUrl(path), { ...init, headers })
  if (res.status === 401 && token) useAuthStore.getState().logout()
  return res
}

async function apiJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const res = await apiFetch(path, init)
  if (!res.ok) {
    const method = init.method ?? 'GET'
    throw new ApiError(res.status, `${method} ${path} failed (${res.status}): ${await errorDetail(res)}`)
  }
  return res.json() as Promise<T>
}

/** URL for EventSource, which cannot send headers: the token goes in ?access_token=. */
export function streamUrl(path: string): string {
  const token = useAuthStore.getState().token
  return token ? `${apiUrl(path)}?access_token=${encodeURIComponent(token)}` : apiUrl(path)
}

export interface AuthConfig {
  auth_required: boolean
  roles: Role[]
}

export function fetchAuthConfig(): Promise<AuthConfig> {
  return apiJson<AuthConfig>('/api/auth/config')
}

export async function login(username: string, password: string): Promise<{ access_token: string; role: Role; username: string }> {
  const res = await fetch(apiUrl('/api/auth/login'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  })
  if (!res.ok) {
    throw new ApiError(res.status, res.status === 429 ? 'Too many attempts. Wait a minute and try again.' : await errorDetail(res))
  }
  return res.json()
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
  return apiJson<HealthStatus>('/api/health')
}

export async function fetchMachines(): Promise<MachineSummary[]> {
  const data = await apiJson<{ machines?: MachineSummary[] }>('/api/machines')
  return data.machines ?? []
}

export async function fetchMachine(machineId: string): Promise<MachineSummary> {
  return apiJson<MachineSummary>(`/api/machines/${encodeURIComponent(machineId)}`)
}

export async function fetchAlerts(limit = 50): Promise<AlertRecord[]> {
  const data = await apiJson<{ alerts?: AlertRecord[] }>(`/api/alerts?limit=${limit}`)
  return data.alerts ?? []
}

export interface AlertQuery {
  machineId?: string
  partId?: string
  states?: string[]
  statuses?: AlertStatus[]
  since?: number
  limit?: number
  offset?: number
}

function queryString(params: Record<string, string | number | undefined>): string {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) {
    if (v !== undefined && v !== '') q.set(k, String(v))
  }
  const str = q.toString()
  return str ? `?${str}` : ''
}

export function fetchAlertPage(q: AlertQuery): Promise<AlertPage> {
  return apiJson<AlertPage>(
    `/api/alerts${queryString({
      machine_id: q.machineId,
      part_id: q.partId,
      state: q.states?.length ? q.states.join(',') : undefined,
      status: q.statuses?.length ? q.statuses.join(',') : undefined,
      since: q.since,
      limit: q.limit ?? 50,
      offset: q.offset ?? 0,
    })}`,
  )
}

export function fetchRiskHistory(machineId: string, minutes: number, partId?: string, maxPoints = 300): Promise<RiskHistory> {
  return apiJson<RiskHistory>(
    `/api/history/${encodeURIComponent(machineId)}/risk${queryString({ minutes, part_id: partId, max_points: maxPoints })}`,
  )
}

export function fetchTelemetryHistory(machineId: string, channel: string, minutes: number, maxPoints = 300): Promise<TelemetryHistory> {
  return apiJson<TelemetryHistory>(
    `/api/history/${encodeURIComponent(machineId)}/telemetry${queryString({ channel, minutes, max_points: maxPoints })}`,
  )
}

export async function fetchChannels(machineId: string): Promise<ChannelInfo[]> {
  const data = await apiJson<{ channels: ChannelInfo[] }>(`/api/history/${encodeURIComponent(machineId)}/channels`)
  return data.channels
}

export async function fetchScenarios(machineId?: string): Promise<{
  active_scenario: string
  hust_ready: boolean
  mafaulda_ready: boolean
  ai4i_ready: boolean
  scenarios: ScenarioDef[]
}> {
  return apiJson(`/api/stream/scenarios${machineId ? `?machine_id=${encodeURIComponent(machineId)}` : ''}`)
}

export async function triggerScenario(
  scenarioId: string,
  machineId?: string,
): Promise<{ status: string; scenario: string; data_source: string; target_part: string | null }> {
  const q = machineId ? `?machine_id=${encodeURIComponent(machineId)}` : ''
  return apiJson(`/api/stream/scenario/${encodeURIComponent(scenarioId)}${q}`, { method: 'POST' })
}

export interface TwinType {
  machine_type: string
  label: string
  blurb: string
  parts: string[]
}

export async function fetchTwinTypes(): Promise<TwinType[]> {
  const data = await apiJson<{ types: TwinType[] }>('/api/machines/twin-types')
  return data.types
}

/** Create a digital twin of the chosen model; the backend starts simulating it right away. */
export async function createTwin(machineType: string, displayName?: string): Promise<MachineSummary> {
  return apiJson<MachineSummary>('/api/machines/twin', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ machine_type: machineType, display_name: displayName || null }),
  })
}

export function modelLabel(machineType: string | undefined): string {
  return machineType === 'machining_center_5ax' ? '5-Axis Machining Center' : 'Compact CNC Mill'
}

export async function triggerReplayPreset(
  preset: 'nominal' | 'inner' | 'outer' | 'ball',
): Promise<{ machine_id: string; part_id: string; file: string; preset: string }> {
  return apiJson(`/api/stream/replay/${preset}`, { method: 'POST' })
}

export async function triggerReplayFile(
  fileName: string,
): Promise<{ machine_id: string; part_id: string; file: string; preset: string }> {
  return apiJson(`/api/stream/replay/file/${encodeURIComponent(fileName)}`, { method: 'POST' })
}

export async function stopReplay(): Promise<void> {
  await apiJson('/api/stream/replay/stop', { method: 'POST' })
}

export async function fetchReplayFiles(): Promise<ReplayFileItem[]> {
  const res = await apiFetch('/api/stream/replay/files')
  if (!res.ok) return []
  const data = await res.json()
  return data.files ?? []
}

export async function setSimulatorOverrides(
  machineId: string,
  overrides: Record<string, number>,
): Promise<void> {
  await apiJson('/api/admin/simulator/override', {
    method: 'POST',
    body: JSON.stringify({ machine_id: machineId, overrides }),
  })
}

export async function clearSimulatorOverrides(machineId: string): Promise<void> {
  await apiJson(`/api/admin/simulator/clear?machine_id=${encodeURIComponent(machineId)}`, { method: 'POST' })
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

export function fetchAlertSummary(): Promise<AlertSummary> {
  return apiJson<AlertSummary>('/api/alerts/summary')
}

export function acknowledgeAlert(alertId: number, note?: string): Promise<AlertRecord> {
  return apiJson(`/api/alerts/${alertId}/ack`, { method: 'POST', body: JSON.stringify({ note: note || null }) })
}

export function resolveAlert(alertId: number, note?: string): Promise<AlertRecord> {
  return apiJson(`/api/alerts/${alertId}/resolve`, { method: 'POST', body: JSON.stringify({ note: note || null }) })
}

export async function fetchWorkOrders(status?: WorkOrderStatus[]): Promise<WorkOrder[]> {
  const q = status?.length ? `?status=${status.join(',')}` : ''
  const data = await apiJson<{ work_orders: WorkOrder[] }>(`/api/maintenance${q}`)
  return data.work_orders
}

export interface NewWorkOrder {
  alert_id?: number
  machine_id?: string
  part_id?: string
  title?: string
  suggested?: string
  priority?: WorkOrderPriority
  notes?: string
}

export function createWorkOrder(body: NewWorkOrder): Promise<WorkOrder> {
  return apiJson('/api/maintenance', { method: 'POST', body: JSON.stringify(body) })
}

export function updateWorkOrder(
  id: number,
  body: { status?: WorkOrderStatus; notes?: string; priority?: WorkOrderPriority },
): Promise<WorkOrder> {
  return apiJson(`/api/maintenance/${id}`, { method: 'PATCH', body: JSON.stringify(body) })
}

export function renameMachine(machineId: string, displayName: string): Promise<MachineSummary> {
  return apiJson(`/api/machines/${encodeURIComponent(machineId)}`, {
    method: 'PATCH',
    body: JSON.stringify({ display_name: displayName }),
  })
}

export function relearnMachine(machineId: string): Promise<{ status: string }> {
  return apiJson(`/api/machines/${encodeURIComponent(machineId)}/relearn`, { method: 'POST' })
}

export function deleteMachine(machineId: string, purgeData: boolean): Promise<{ deleted: string; purged_rows: Record<string, number> }> {
  return apiJson(`/api/machines/${encodeURIComponent(machineId)}?purge_data=${purgeData}`, { method: 'DELETE' })
}

/** Download a CSV through apiFetch (a plain link could not send the auth token). */
export async function downloadCsv(path: string, filename: string): Promise<void> {
  const res = await apiFetch(path)
  if (!res.ok) throw new ApiError(res.status, `Download failed (${res.status}): ${await errorDetail(res)}`)
  const url = URL.createObjectURL(await res.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}

export function learnOperatingPoint(machineId: string): Promise<{ learned: string[]; waiting: Record<string, number> }> {
  return apiJson(`/api/machines/${encodeURIComponent(machineId)}/learn-operating-point`, { method: 'POST' })
}
