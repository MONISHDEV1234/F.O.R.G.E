import type { MachineSummary, NamurCode, PartHealth, ScenarioDef } from '../types/forge'

export const OFFLINE_SCENARIOS: ScenarioDef[] = [
  { id: 'healthy', label: 'Healthy (Baseline)', target_part: null, data_source: 'real replay' },
  { id: 'inner', label: 'Bearing wear (inner)', target_part: 'spindle', data_source: 'real replay' },
  { id: 'outer', label: 'Bearing wear (outer)', target_part: 'spindle', data_source: 'real replay' },
  { id: 'ball', label: 'Bearing wear (ball)', target_part: 'spindle', data_source: 'real replay' },
  { id: 'unbalance', label: 'Unbalance', target_part: 'drive_motor', data_source: 'real replay' },
  { id: 'misalignment', label: 'Misalignment', target_part: 'drive_motor', data_source: 'real replay' },
  { id: 'tool_wear', label: 'Tool wear (AI4I 2020)', target_part: 'tool_holder', data_source: 'published synthetic' },
  { id: 'overheating', label: 'Overheating', target_part: 'electrical_cabinet', data_source: 'simulated' },
  { id: 'electrical_overload', label: 'Electrical overload', target_part: 'electrical_cabinet', data_source: 'simulated' },
  { id: 'coolant_loss', label: 'Coolant loss', target_part: 'coolant', data_source: 'simulated' },
]

const NAMUR_META: Record<NamurCode, { label: string; color: string }> = {
  N: { label: 'Normal', color: '#22c55e' },
  C: { label: 'Check Function', color: '#3b82f6' },
  M: { label: 'Maintenance Required', color: '#eab308' },
  O: { label: 'Out of Specification', color: '#f97316' },
  F: { label: 'Failure', color: '#ef4444' },
}

function namurFromRisk(risk: number): NamurCode {
  if (risk >= 75) return 'F'
  if (risk >= 55) return 'O'
  if (risk >= 35) return 'M'
  return 'N'
}

export function buildOfflineSnapshot(scenario: string, tick: number): MachineSummary {
  const ts = Date.now() / 1000
  const wave = Math.sin(tick * 0.45)

  const mkPart = (
    part_id: string,
    label: string,
    mesh: string,
    data_source: string,
    data_source_label: string,
    camera: { pos: number[]; look: number[] },
    sensors: Record<string, { val: number; mean: number; std: number }>,
    risk: number,
    explanation: string,
    recommendation: string,
    fault_modes: string[],
  ): PartHealth => {
    const code = namurFromRisk(risk)
    const bands = Object.entries(sensors).map(([sensor, s]) => ({
      sensor,
      value: Number(s.val.toFixed(3)),
      mean: s.mean,
      std: s.std,
      z_score: Number(((s.val - s.mean) / Math.max(s.std, 1e-6)).toFixed(2)),
    }))
    const sorted = [...bands].sort((a, b) => Math.abs(b.z_score) - Math.abs(a.z_score))
    const totalZ = sorted.reduce((acc, b) => acc + Math.abs(b.z_score), 0) || 1
    const top = sorted[0]
    return {
      part_id,
      label,
      mesh,
      data_source,
      data_source_label,
      fault_modes,
      recommendation,
      baseline_bands: bands,
      baseline_coverage: {
        status: 'broad',
        train_windows: 300,
        note: 'Scripted offline-sim baseline',
      },
      camera,
      fitted: true,
      baseline_windows: 300,
      risk_raw: Number(risk.toFixed(1)),
      risk_ema: Number(risk.toFixed(1)),
      namur_code: code,
      namur_label: NAMUR_META[code].label,
      namur_color: NAMUR_META[code].color,
      sensors: Object.fromEntries(bands.map((b) => [b.sensor, b.value])),
      sensor_health: { healthy: true, missing_channels: [], stale: false },
      attribution: {
        top_sensor: top.sensor,
        top_feature: top.sensor,
        top_z: top.z_score,
        direction: top.z_score >= 0 ? 'high' : 'low',
        contributions: sorted.map((b) => ({
          sensor: b.sensor,
          feature: b.sensor,
          z_score: b.z_score,
          abs_z: Math.abs(b.z_score),
          direction: b.z_score >= 0 ? 'high' : 'low',
          share_pct: Number(((Math.abs(b.z_score) / totalZ) * 100).toFixed(1)),
        })),
      },
      explanation,
      explanation_source: 'template',
      replay_meta: null,
      last_ts: ts,
      last_dt: 0.25,
    }
  }

  const spFault = scenario === 'inner' || scenario === 'outer' || scenario === 'ball'
  const spRisk = spFault ? 84.5 + wave * 3.0 : 11.2 + wave * 1.5
  const motorFault = scenario === 'unbalance' || scenario === 'misalignment'
  const motorRisk = motorFault ? 79.0 + wave * 2.5 : scenario === 'overheating' ? 62.0 : 12.0 + wave * 1.2
  const toolFault = scenario === 'tool_wear'
  const toolRisk = toolFault ? 77.5 + wave * 2.0 : 10.5 + wave * 1.0
  const cabFault = scenario === 'overheating' || scenario === 'electrical_overload'
  const cabRisk = cabFault ? 81.0 + wave * 2.5 : 11.5 + wave * 1.1
  const coolFault = scenario === 'coolant_loss'
  const coolRisk = coolFault ? 83.0 + wave * 2.0 : 9.8 + wave * 0.9

  const parts: PartHealth[] = [
    mkPart(
      'spindle',
      'Spindle & Bearings',
      'spindle_group',
      'replay',
      'real replay',
      { pos: [0.6, 0.9, 1.2], look: [0, 0.7, 0] },
      {
        env_band_2_300_800Hz: { val: spFault ? 0.048 : 0.008, mean: 0.008, std: 0.009 },
        spindle_vib_rms: { val: spFault ? 1.12 + wave * 0.06 : 0.30, mean: 0.30, std: 0.03 },
        rpm: { val: 3200 + wave * 15, mean: 3200, std: 25 },
      },
      spRisk,
      spFault
        ? `High-frequency vibration & envelope energy deviating high from baseline (${scenario} scripted playback).`
        : 'Operating within learned healthy baseline.',
      spFault
        ? 'Inspect spindle bearing housing for race/ball spalling and check lubrication.'
        : 'No action needed — operating within learned healthy baseline.',
      ['bearing_wear', 'unbalance', 'shaft_misalignment'],
    ),
    mkPart(
      'drive_motor',
      'Drive Motor',
      'motor_group',
      motorFault ? 'replay' : 'simulated',
      motorFault ? 'real replay' : 'simulated',
      { pos: [-0.8, 0.6, 1.0], look: [-0.4, 0.5, 0] },
      {
        motor_vib_rms: { val: motorFault ? 0.98 + wave * 0.05 : 0.25, mean: 0.25, std: 0.025 },
        motor_temp: { val: scenario === 'overheating' ? 96.0 : 62.0, mean: 62.0, std: 1.5 },
        motor_current: { val: scenario === 'electrical_overload' ? 18.2 : 11.5, mean: 11.5, std: 0.5 },
      },
      motorRisk,
      motorFault
        ? `Drive Motor: motor_vib_rms deviating high from baseline (${scenario} scripted playback).`
        : 'Operating within learned healthy baseline.',
      motorFault
        ? 'Inspect rotor/pulley balance and motor shaft coupling alignment.'
        : 'No action needed — operating within learned healthy baseline.',
      ['unbalance', 'misalignment', 'overload', 'overheating'],
    ),
    mkPart(
      'ball_screw',
      'Ball Screw / Axis Drive',
      'ballscrew_group',
      'simulated',
      'simulated',
      { pos: [0.0, 0.3, 1.5], look: [0, 0.3, 0] },
      {
        feed_force: { val: 480 + wave * 8, mean: 480, std: 16 },
        axis_vib_rms: { val: 0.18, mean: 0.18, std: 0.02 },
        position_error: { val: 0.012, mean: 0.012, std: 0.004 },
      },
      10.4 + wave * 0.8,
      'Operating within learned healthy baseline.',
      'No action needed — operating within learned healthy baseline.',
      ['screw_wear', 'backlash_increase', 'nut_pitting'],
    ),
    mkPart(
      'coolant',
      'Coolant System',
      'coolant_group',
      'simulated',
      'simulated',
      { pos: [-1.0, 0.2, 0.8], look: [-0.5, 0.2, 0] },
      {
        coolant_flow: { val: coolFault ? 2.1 : 12.5, mean: 12.5, std: 0.4 },
        coolant_pressure: { val: coolFault ? 0.5 : 3.2, mean: 3.2, std: 0.15 },
        coolant_temp: { val: coolFault ? 41.0 : 23.0, mean: 23.0, std: 0.5 },
      },
      coolRisk,
      coolFault
        ? 'Coolant System: coolant_flow deviating low from baseline (z=-26.00); inspect coolant system.'
        : 'Operating within learned healthy baseline.',
      coolFault
        ? 'Inspect coolant hoses, fittings, filter screen, and sump tank level.'
        : 'No action needed — operating within learned healthy baseline.',
      ['clog', 'pump_degradation', 'leak'],
    ),
    mkPart(
      'tool_holder',
      'Tool & Holder',
      'tool_group',
      toolFault ? 'published synthetic' : 'simulated',
      toolFault ? 'published synthetic' : 'simulated',
      { pos: [0.3, 0.1, 1.3], look: [0, 0.1, 0] },
      {
        cutting_force: { val: toolFault ? 540 : 320, mean: 320, std: 15 },
        tool_vib_rms: { val: toolFault ? 0.72 : 0.22, mean: 0.22, std: 0.03 },
        tool_temp: { val: toolFault ? 165 : 85, mean: 85, std: 3.5 },
      },
      toolRisk,
      toolFault
        ? 'Tool & Holder: cutting_force & tool_temp deviating high from baseline (AI4I scripted playback).'
        : 'Operating within learned healthy baseline.',
      toolFault
        ? 'Index or replace cutting insert and verify tool offset.'
        : 'No action needed — operating within learned healthy baseline.',
      ['tool_wear', 'tool_breakage', 'chatter'],
    ),
    mkPart(
      'electrical_cabinet',
      'Electrical Cabinet',
      'cabinet_group',
      'simulated',
      'simulated',
      { pos: [1.2, 0.5, 0.6], look: [0.6, 0.5, 0] },
      {
        cabinet_temp: { val: scenario === 'overheating' ? 74.0 : 38.0, mean: 38.0, std: 1.0 },
        power_draw: { val: scenario === 'electrical_overload' ? 15.6 : 7.2, mean: 7.2, std: 0.3 },
        voltage_ripple: { val: scenario === 'electrical_overload' ? 1.55 : 0.15, mean: 0.15, std: 0.03 },
      },
      cabRisk,
      cabFault
        ? `Electrical Cabinet: ${scenario === 'overheating' ? 'cabinet_temp' : 'power_draw'} deviating high from baseline.`
        : 'Operating within learned healthy baseline.',
      cabFault
        ? 'Check VFD drive load, cabinet intake filters, and enclosure fan operation.'
        : 'No action needed — operating within learned healthy baseline.',
      ['overcurrent', 'thermal_runaway', 'capacitor_degradation'],
    ),
  ]

  const overall_risk = Math.max(...parts.map((p) => p.risk_ema))
  const worstCode = namurFromRisk(overall_risk)

  return {
    machine_id: 'cnc_mill_01',
    machine_type: 'cnc_mill',
    display_name: 'CNC Machining Centre (Offline Scripted)',
    baseline_state: 'active',
    baseline_pct: 100,
    active_scenario: scenario,
    overall_risk: Number(overall_risk.toFixed(1)),
    namur_code: worstCode,
    namur_label: NAMUR_META[worstCode].label,
    baseline_coverage: {
      status: 'broad',
      train_windows: 300,
      note: 'Offline scripted playback',
    },
    parts,
  }
}
