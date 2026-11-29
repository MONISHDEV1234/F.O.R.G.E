export type NamurCode = 'N' | 'M' | 'O' | 'F' | 'C'
export type DataSourceKind = 'simulated' | 'replay' | 'live node'

export interface SensorContribution {
  sensor: string
  feature: string
  z_score: number
  abs_z: number
  direction: string
  share_pct: number
}

export interface AttributionResult {
  top_sensor: string
  top_feature: string
  top_z: number
  direction: string
  contributions: SensorContribution[]
}

export interface BaselineCoverage {
  status: 'collecting' | 'narrow' | 'partial' | 'broad'
  train_windows: number
  note: string
}

export interface SensorHealth {
  healthy: boolean
  missing_channels: string[]
  stale: boolean
}

export interface ReplayMeta {
  active: boolean
  preset: string
  file: string
  bearing_model: string
  load_w: string
  fault_type: string
  baseline_files: string[]
  window_idx?: number
  waveform_window_idx?: number
  fft_bands: Array<{ band: string; energy: number }>
  waveform: Array<{ i: number; v: number }>
}

export interface ReplayFileItem {
  file: string
  fault_type: string
  bearing_model: string
  load_w: string
  n_segments: number
}

export interface PartHealth {
  part_id: string
  label: string
  mesh: string
  data_source: string
  raw_data_source?: string
  fault_modes: string[]
  camera: { pos?: number[]; look?: number[] }
  fitted: boolean
  baseline_windows: number
  risk_raw: number
  risk_ema: number
  namur_code: NamurCode
  namur_label: string
  namur_color: string
  sensors: Record<string, number>
  sensor_health?: SensorHealth
  top_feature_groups?: string[]
  attribution: AttributionResult | null
  explanation?: string
  replay_meta?: ReplayMeta | null
  last_ts: number
  last_dt: number | null
}

export interface MachineSummary {
  machine_id: string
  machine_type: string
  display_name: string
  baseline_state: string
  baseline_pct: number
  overall_risk: number
  namur_code: NamurCode
  namur_label: string
  baseline_coverage?: BaselineCoverage
  parts: PartHealth[]
}

export interface AlertRecord {
  id: number
  machine_id: string
  part_id: string
  ts: number
  namur_state: NamurCode
  risk_score: number
  top_sensor: string | null
  explanation: string | null
  explain_src: string | null
}
