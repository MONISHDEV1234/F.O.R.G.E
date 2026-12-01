import { useEffect, useMemo, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import {
  clearSimulatorOverrides,
  fetchMachine,
  fetchReplayFiles,
  fetchScenarios,
  inferDataSource,
  setSimulatorOverrides,
  stopReplay,
  triggerReplayFile,
  triggerScenario,
} from '../api/client'
import { BaselineCoverageBadge } from '../components/BaselineCoverageBadge'
import { DataSourceBadge } from '../components/DataSourceBadge'
import { MachineTwin3D } from '../components/MachineTwin3D'
import { NamurBadge } from '../components/NamurBadge'
import { PartInspectorPanel } from '../components/PartInspectorPanel'
import { useMachineStream } from '../hooks/useMachineStream'
import { useForgeStore } from '../store/useForgeStore'
import type { DataSourceKind, NamurCode, PartHealth } from '../types/forge'
import { buildOfflineSnapshot, OFFLINE_SCENARIOS } from '../utils/offlineSim'

interface RiskSample {
  t: string
  risk: number
}

const NAMUR_SEVERITY: Record<NamurCode, number> = {
  F: 4,
  O: 3,
  M: 2,
  C: 1,
  N: 0,
}

const DEMO_STEPS: Array<{ preset: 'healthy' | 'inner' | 'outer' | 'ball'; caption: string }> = [
  {
    preset: 'healthy',
    caption:
      'Step 1/4 — Replaying N604.mat (400 W normal). Model trained on healthy 0/200 W data only (N600, N602); N604 was never seen in training.',
  },
  {
    preset: 'inner',
    caption:
      'Step 2/4 — Replaying I604.mat (400 W inner-race fault, unseen). Auto-focus flies to Spindle & Bearings (NAMUR F).',
  },
  {
    preset: 'outer',
    caption:
      'Step 3/4 — Replaying O604.mat (400 W outer-race fault, unseen). High-frequency band deviates; template advises housing inspection.',
  },
  {
    preset: 'ball',
    caption:
      'Step 4/4 — Replaying B604.mat (400 W ball fault, unseen). Envelope-spectrum bands deviate from healthy baseline.',
  },
]

function sortPartsWorstFirst(parts: PartHealth[]): PartHealth[] {
  return [...parts].sort((a, b) => {
    const sevDiff = (NAMUR_SEVERITY[b.namur_code] ?? 0) - (NAMUR_SEVERITY[a.namur_code] ?? 0)
    if (sevDiff !== 0) return sevDiff
    return b.risk_ema - a.risk_ema
  })
}

function buildStatusHeadline(parts: PartHealth[], baselineState: string): string {
  if (baselineState === 'collecting') {
    return 'Collecting healthy baseline windows across all components…'
  }
  const ranked = sortPartsWorstFirst(parts)
  const worst = ranked[0]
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

export function MachineTwinPage() {
  const { id } = useParams<{ id: string }>()
  const machineId = id ?? 'cnc_mill_01'
  const selectedPartId = useForgeStore((s) => s.selectedPartId)
  const setSelectedPartId = useForgeStore((s) => s.setSelectedPartId)
  const setSelectedMachineId = useForgeStore((s) => s.setSelectedMachineId)
  const autoFocus = useForgeStore((s) => s.autoFocus)
  const setAutoFocus = useForgeStore((s) => s.setAutoFocus)
  const offlineSimMode = useForgeStore((s) => s.offlineSimMode)
  const setOfflineSimMode = useForgeStore((s) => s.setOfflineSimMode)

  const [autoFocusPaused, setAutoFocusPaused] = useState(false)
  const [history, setHistory] = useState<RiskSample[]>([])
  const [replayMsg, setReplayMsg] = useState<string | null>(null)
  const [replayError, setReplayError] = useState<string | null>(null)
  const [selectedScenario, setSelectedScenario] = useState<string>('healthy')
  const [offlineTick, setOfflineTick] = useState(0)

  const [demoRunning, setDemoRunning] = useState(false)
  const [demoStepIdx, setDemoStepIdx] = useState(0)
  const [demoStepSec, setDemoStepSec] = useState(12)
  const demoTimerRef = useRef<number | null>(null)

  const [selectedFile, setSelectedFile] = useState('')
  const [howItWorksOpen, setHowItWorksOpen] = useState(false)
  const [advancedOpen, setAdvancedOpen] = useState(false)

  const [manualSliders, setManualSliders] = useState<Record<string, number>>({
    spindle_vib_rms: 0.3,
    motor_temp: 62.0,
    motor_current: 11.5,
    cutting_force: 320.0,
    coolant_flow: 12.5,
    cabinet_temp: 38.0,
    power_draw: 7.2,
  })

  useEffect(() => {
    setSelectedMachineId(machineId)
    setHistory([])
  }, [machineId, setSelectedMachineId])

  useEffect(() => {
    return () => {
      if (demoTimerRef.current !== null) window.clearTimeout(demoTimerRef.current)
    }
  }, [])

  // Offline-sim deterministic ticker
  useEffect(() => {
    if (!offlineSimMode) return
    const timer = window.setInterval(() => {
      setOfflineTick((t) => t + 1)
    }, 600)
    return () => window.clearInterval(timer)
  }, [offlineSimMode])

  const { data: polledMachine, isLoading, isError } = useQuery({
    queryKey: ['machine', machineId],
    queryFn: () => fetchMachine(machineId),
    refetchInterval: 2_500,
    enabled: !offlineSimMode,
  })

  const { data: replayFiles = [] } = useQuery({
    queryKey: ['replay-files'],
    queryFn: fetchReplayFiles,
    staleTime: 60_000,
    enabled: !offlineSimMode,
  })

  const { data: scenarioInfo } = useQuery({
    queryKey: ['scenarios'],
    queryFn: fetchScenarios,
    staleTime: 15_000,
    enabled: !offlineSimMode,
  })

  const { snapshot: streamMachine, connected: sseConnected } = useMachineStream(
    offlineSimMode ? '' : machineId,
  )

  const offlineMachine = useMemo(
    () => (offlineSimMode ? buildOfflineSnapshot(selectedScenario, offlineTick) : null),
    [offlineSimMode, selectedScenario, offlineTick],
  )

  const machine = offlineSimMode ? offlineMachine : (streamMachine ?? polledMachine)
  const scenarios = offlineSimMode
    ? OFFLINE_SCENARIOS
    : (scenarioInfo?.scenarios ?? OFFLINE_SCENARIOS)

  const hasLiveNode = useMemo(
    () => (machine?.parts ?? []).some((p) => p.data_source === 'live node'),
    [machine?.parts],
  )

  const rankedParts = useMemo(
    () => sortPartsWorstFirst(machine?.parts ?? []),
    [machine?.parts],
  )

  // Auto-focus effect: fly to highest-severity faulty component; overview when all normal
  useEffect(() => {
    if (!machine || !autoFocus || autoFocusPaused) return
    const worst = rankedParts[0]
    const targetId =
      worst && worst.namur_code !== 'N' && worst.namur_code !== 'C' ? worst.part_id : null
    if (targetId !== selectedPartId) {
      setSelectedPartId(targetId)
    }
  }, [machine, rankedParts, autoFocus, autoFocusPaused, selectedPartId, setSelectedPartId])

  const activePart =
    machine?.parts.find((p) => p.part_id === selectedPartId) ?? rankedParts[0] ?? null
  const replayPart =
    machine?.parts.find((p) => p.replay_meta?.active) ??
    machine?.parts.find((p) => p.part_id === 'spindle') ??
    activePart
  const replayMeta = replayPart?.replay_meta ?? null

  useEffect(() => {
    if (!activePart) return
    setHistory((prev) => {
      const label = new Date().toLocaleTimeString([], { hour12: false })
      const next = [...prev, { t: label, risk: Number(activePart.risk_ema.toFixed(1)) }]
      return next.slice(-40)
    })
  }, [activePart?.part_id, activePart?.last_ts, activePart?.risk_ema])

  const runScenario = async (scenarioId: string) => {
    setReplayError(null)
    setSelectedScenario(scenarioId)
    setAutoFocusPaused(false)
    if (!autoFocus) setAutoFocus(true)
    if (offlineSimMode) {
      setReplayMsg(`Offline scripted playback: ${scenarioId}`)
      return
    }
    setReplayMsg(`Starting scenario "${scenarioId}"…`)
    try {
      const res = await triggerScenario(scenarioId)
      setReplayMsg(`Scenario "${res.scenario}" active (${res.data_source})`)
    } catch (err) {
      setReplayMsg(null)
      setReplayError(err instanceof Error ? err.message : 'Scenario request failed')
    }
  }

  const startDemo = () => {
    if (demoTimerRef.current !== null) window.clearTimeout(demoTimerRef.current)
    setDemoRunning(true)
    const advance = async (idx: number) => {
      setDemoStepIdx(idx)
      await runScenario(DEMO_STEPS[idx].preset)
      if (idx + 1 < DEMO_STEPS.length) {
        demoTimerRef.current = window.setTimeout(() => {
          void advance(idx + 1)
        }, demoStepSec * 1000)
      } else {
        demoTimerRef.current = window.setTimeout(() => {
          setDemoRunning(false)
        }, demoStepSec * 1000)
      }
    }
    void advance(0)
  }

  const stopAndReset = async () => {
    if (demoTimerRef.current !== null) {
      window.clearTimeout(demoTimerRef.current)
      demoTimerRef.current = null
    }
    setDemoRunning(false)
    setDemoStepIdx(0)
    setSelectedScenario('healthy')
    setAutoFocusPaused(false)
    setReplayMsg(null)
    setReplayError(null)
    if (offlineSimMode) return
    try {
      await stopReplay()
    } catch {
      // ignore if backend already reset
    }
  }

  const handleManualPartSelect = (pid: string | null) => {
    setSelectedPartId(pid)
    if (pid !== null) {
      setAutoFocusPaused(true)
    } else {
      setAutoFocusPaused(false)
    }
  }

  const handleToggleAutoFocus = () => {
    if (autoFocusPaused) {
      setAutoFocusPaused(false)
      setAutoFocus(true)
    } else {
      setAutoFocus(!autoFocus)
    }
  }

  if (!offlineSimMode && isLoading) {
    return <div className="text-sm text-slate-400">Loading 3D twin…</div>
  }
  if (!machine || (!offlineSimMode && isError)) {
    return <div className="text-sm text-red-400">Machine &ldquo;{machineId}&rdquo; not found.</div>
  }

  const activeScenarioDef = scenarios.find((s) => s.id === selectedScenario)
  const scenarioSourceLabel =
    activeScenarioDef?.data_source === 'real replay'
      ? 'real recorded data (replay)'
      : activeScenarioDef?.data_source === 'published synthetic'
        ? 'published synthetic (AI4I 2020)'
        : 'SIMULATED'

  const machineDataSource: DataSourceKind =
    activePart?.data_source_label === 'real replay' || activePart?.data_source === 'replay'
      ? 'real replay'
      : inferDataSource(machine)

  const headline = buildStatusHeadline(machine.parts, machine.baseline_state)

  return (
    <div className="mx-auto flex w-full max-w-[1600px] flex-col gap-2.5">
      {/* Status Headline + Small Machine Summary Strip */}
      <div className="uk-panel flex flex-wrap items-center justify-between gap-2 px-3 py-2">
        <div className="flex flex-col gap-1">
          <div className="flex flex-wrap items-center gap-2.5">
            <NamurBadge code={machine.namur_code} label={machine.namur_label} />
            <h1
              data-testid="status-headline"
              className={`text-base font-bold tracking-tight md:text-lg ${
                machine.namur_code === 'F' || machine.namur_code === 'O'
                  ? 'text-red-400'
                  : machine.namur_code === 'M'
                    ? 'text-amber-300'
                    : 'text-sky-300'
              }`}
            >
              {headline}
            </h1>
          </div>
          <div className="flex flex-wrap items-center gap-3 font-mono text-[11px] text-slate-400">
            <span>{machine.display_name || machine.machine_id}</span>
            <span>·</span>
            <span>Machine Risk: {machine.overall_risk.toFixed(1)}/100</span>
            <span>·</span>
            <span>Baseline: {machine.baseline_state} ({machine.baseline_pct.toFixed(0)}%)</span>
            <BaselineCoverageBadge coverage={machine.baseline_coverage} />
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setAdvancedOpen((v) => !v)}
            className="rounded border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-xs font-medium text-slate-200 hover:border-cyan-400"
          >
            {advancedOpen ? 'Close Engineer' : 'Advanced / engineer'}
          </button>
          <button
            type="button"
            onClick={() => setHowItWorksOpen((v) => !v)}
            className="rounded border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-xs font-medium text-slate-200 hover:border-cyan-400"
          >
            {howItWorksOpen ? 'Close Guide' : 'How This Works'}
          </button>
          <span
            className={`rounded border px-2 py-0.5 text-[11px] font-mono ${
              offlineSimMode
                ? 'border-amber-500/40 bg-amber-500/10 text-amber-300'
                : sseConnected
                  ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                  : 'border-slate-700 bg-slate-800 text-slate-400'
            }`}
          >
            {offlineSimMode ? 'offline-sim' : sseConnected ? 'SSE live' : 'polling'}
          </span>
        </div>
      </div>

      {/* How This Works Drawer */}
      {howItWorksOpen && (
        <div
          data-testid="how-it-works-drawer"
          className="rounded-lg border border-cyan-500/30 bg-slate-900/90 p-4 text-xs text-slate-300"
        >
          <h3 className="mb-2 text-sm font-semibold text-cyan-300">How F.O.R.G.E. v4.0 Works</h3>
          <ul className="grid grid-cols-1 gap-1.5 md:grid-cols-2">
            <li>
              <strong>Data sources per component:</strong> Spindle bearings use real{' '}
              <strong>HUST</strong> recordings (51.2 kHz); Drive Motor imbalance/misalignment use{' '}
              real <strong>MaFaulDa</strong> recordings (50 kHz); Tool &amp; Holder uses{' '}
              <strong>UCI AI4I 2020</strong> (published synthetic); Coolant, Ball Screw &amp; Cabinet are{' '}
              <strong>SIMULATED</strong>.
            </li>
            <li>
              <strong>Zero-label training:</strong> Unsupervised per-part <code>IsolationForest</code>{' '}
              trained strictly on healthy baseline windows.
            </li>
            <li>
              <strong>Risk Index (0–100):</strong> Heuristic severity index calibrated from training{' '}
              <code>healthy_median</code> &amp; <code>healthy_iqr</code> — <strong>not a probability</strong>.
            </li>
            <li>
              <strong>Features deviating most:</strong> Z-score attribution reports which features deviate most —{' '}
              <strong>not a fault-type diagnosis</strong>.
            </li>
            <li className="md:col-span-2 text-slate-400">
              <strong>Benchmarked HUST Pooled Primary (docs/benchmark.md, 150 s normal):</strong> AUROC{' '}
              <code>0.9663</code> [0.9125, 0.9978] · Window FAR <code>7.10%</code> · Fault Recall{' '}
              <code>93.37%</code> (<code>82/84</code> files; weakest <code>outer</code> at <code>80.17%</code>).
            </li>
          </ul>
        </div>
      )}

      {/* Advanced / Engineer Drawer */}
      {advancedOpen && (
        <div
          data-testid="advanced-drawer"
          className="rounded-lg border border-amber-500/30 bg-slate-900/90 p-4 text-xs text-slate-200 flex flex-col gap-3"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
            <div>
              <h3 className="text-sm font-semibold text-amber-300">Advanced / Engineer Controls</h3>
              <p className="text-[11px] text-slate-400">
                Manual simulator sensor overrides and browser-only offline-sim fallback toggle.
              </p>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                data-testid="offline-sim-toggle"
                onClick={() => setOfflineSimMode(!offlineSimMode)}
                className={`rounded border px-2.5 py-1 text-xs font-semibold ${
                  offlineSimMode
                    ? 'border-amber-400 bg-amber-500/20 text-amber-200'
                    : 'border-slate-700 bg-slate-800 text-slate-300 hover:border-amber-400'
                }`}
              >
                Offline-sim mode: {offlineSimMode ? 'ON' : 'OFF'}
              </button>
              {!offlineSimMode && (
                <button
                  type="button"
                  onClick={() => void clearSimulatorOverrides(machineId)}
                  className="rounded border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs text-slate-200 hover:border-cyan-400"
                >
                  Clear Overrides
                </button>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-4">
            {[
              { key: 'spindle_vib_rms', label: 'Spindle Vib RMS', min: 0.1, max: 2.5, step: 0.05 },
              { key: 'motor_temp', label: 'Motor Temp (°C)', min: 40, max: 130, step: 1 },
              { key: 'motor_current', label: 'Motor Current (A)', min: 5, max: 25, step: 0.5 },
              { key: 'cutting_force', label: 'Cutting Force (N)', min: 150, max: 700, step: 10 },
              { key: 'coolant_flow', label: 'Coolant Flow (L/m)', min: 0.5, max: 20, step: 0.5 },
              { key: 'cabinet_temp', label: 'Cabinet Temp (°C)', min: 25, max: 95, step: 1 },
              { key: 'power_draw', label: 'Power Draw (kW)', min: 3, max: 20, step: 0.5 },
            ].map((s) => (
              <label key={s.key} className="flex flex-col gap-1 rounded border border-slate-800 bg-slate-950/60 p-2">
                <div className="flex justify-between font-mono text-[11px]">
                  <span className="text-slate-300">{s.label}</span>
                  <span className="text-cyan-300">{manualSliders[s.key]}</span>
                </div>
                <input
                  type="range"
                  min={s.min}
                  max={s.max}
                  step={s.step}
                  value={manualSliders[s.key]}
                  disabled={offlineSimMode}
                  onChange={(e) => {
                    const v = Number(e.target.value)
                    setManualSliders((prev) => ({ ...prev, [s.key]: v }))
                    void setSimulatorOverrides(machineId, { [s.key]: v })
                  }}
                />
              </label>
            ))}
          </div>
        </div>
      )}

      {/* Scenario Selector + Demo Mode */}
      <div className="uk-panel flex flex-col gap-1 px-3 py-2">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5">
            <label className="flex items-center gap-2 text-xs font-medium text-slate-300">
              <span>Scenario:</span>
              <select
                data-testid="scenario-select"
                aria-label="Scenario"
                value={selectedScenario}
                onChange={(e) => void runScenario(e.target.value)}
                className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs font-medium text-slate-100"
              >
                {scenarios.map((sc) => (
                  <option key={sc.id} value={sc.id}>
                    {sc.label}
                  </option>
                ))}
                {hasLiveNode && <option value="live">Live source (edge ingest)</option>}
              </select>
            </label>

            <span
              data-testid="scenario-source-badge"
              className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${
                scenarioSourceLabel.includes('real')
                  ? 'border-purple-400/50 bg-purple-500/15 text-purple-200'
                  : scenarioSourceLabel.includes('published')
                    ? 'border-amber-400/50 bg-amber-500/15 text-amber-200'
                    : 'border-slate-500/50 bg-slate-700/60 text-slate-200'
              }`}
            >
              {scenarioSourceLabel}
            </span>

            {!offlineSimMode && (
              <select
                aria-label="Pick a HUST file"
                value={selectedFile}
                onChange={async (e) => {
                  const fn = e.target.value
                  setSelectedFile(fn)
                  if (!fn) return
                  setReplayError(null)
                  setAutoFocusPaused(false)
                  try {
                    const res = await triggerReplayFile(fn)
                    setSelectedScenario(res.preset)
                    setReplayMsg(`Replaying ${res.file} (${res.preset}) on ${res.machine_id}/spindle`)
                  } catch (err) {
                    setReplayError(err instanceof Error ? err.message : 'File replay failed')
                  }
                }}
                className="rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-200"
              >
                <option value="">Pick a HUST file…</option>
                {replayFiles.map((f) => (
                  <option key={f.file} value={f.file}>
                    {f.file} ({f.fault_type}, {f.bearing_model}, {f.load_w})
                  </option>
                ))}
              </select>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={startDemo}
              disabled={demoRunning}
              className="rounded-md bg-cyan-500 px-3 py-1.5 text-xs font-bold text-slate-950 hover:bg-cyan-400 disabled:opacity-50"
            >
              {demoRunning ? `Demo Running (${demoStepIdx + 1}/4)…` : 'Start Demo'}
            </button>
            <button
              type="button"
              onClick={stopAndReset}
              className="rounded-md border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-semibold text-slate-200 hover:border-red-400"
            >
              Stop / Reset
            </button>
            <label className="flex items-center gap-1 text-xs text-slate-400">
              <span>Step:</span>
              <select
                value={demoStepSec}
                onChange={(e) => setDemoStepSec(Number(e.target.value))}
                aria-label="Demo step duration"
                className="rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-xs text-slate-200"
              >
                <option value={5}>5 s</option>
                <option value={12}>12 s</option>
                <option value={18}>18 s</option>
              </select>
            </label>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
          <span>
            {demoRunning
              ? DEMO_STEPS[demoStepIdx].caption
              : replayMeta
                ? `Active file: ${replayMeta.file} (${replayMeta.bearing_model}, ${replayMeta.load_w}) · Baseline: ${replayMeta.baseline_files.join(', ')}`
                : replayMsg ?? 'Select a scenario or click Start Demo; camera auto-focuses on the worst component.'}
          </span>
          {replayError && <span className="text-red-400">{replayError}</span>}
        </div>
      </div>

      {/* Main Single-Page 3-Column Bento Grid */}
      <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-12">
        <div className="flex flex-col gap-2.5 lg:col-span-7 xl:col-span-5">
          <MachineTwin3D
            machineId={machine.machine_id}
            parts={machine.parts}
            selectedPartId={selectedPartId}
            dataSource={machineDataSource}
            activePreset={selectedScenario}
            autoFocus={autoFocus}
            autoFocusPaused={autoFocusPaused}
            onToggleAutoFocus={handleToggleAutoFocus}
            onSelectPart={handleManualPartSelect}
          />

          {/* Live Vibration Waveform & FFT Spectrum */}
          <div
            data-testid="hust-evidence-panel"
            className="uk-panel grid grid-cols-1 gap-2.5 p-3 md:grid-cols-2"
          >
            <div>
              <h3 className="mb-0.5 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                Vibration waveform (replayed real data)
              </h3>
              <p className="mb-1 text-[10px] text-slate-400">
                {replayMeta && replayMeta.waveform.length > 0
                  ? `Recorded vibration excerpt from ${replayMeta.file}, window ${replayMeta.waveform_window_idx ?? 0} (1,024 samples @ ${replayMeta.fs_label ?? '51.2 kHz'})`
                  : 'Select Bearing wear (HUST) or Unbalance/Misalignment (MaFaulDa) to view waveform'}
              </p>
              <div className="h-24 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={replayMeta?.waveform ?? []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="i" hide />
                    <YAxis stroke="#64748b" fontSize={9} width={28} />
                    <Line
                      type="monotone"
                      dataKey="v"
                      stroke="#38bdf8"
                      strokeWidth={1.5}
                      dot={false}
                      isAnimationActive={false}
                    />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div>
              <h3 className="mb-0.5 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                Computed features per window
              </h3>
              <p className="mb-1 text-[10px] text-slate-400">
                {replayMeta && replayMeta.fft_bands.length > 0
                  ? `Window ${replayMeta.window_idx ?? 0} · 5 FFT bands up to ${replayMeta.nyquist_label ?? '25.6 kHz'} Nyquist`
                  : '5 FFT bands up to Nyquist'}
              </p>
              <div className="h-24 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={replayMeta?.fft_bands ?? []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="band" stroke="#64748b" fontSize={9} />
                    <YAxis stroke="#64748b" fontSize={9} width={28} />
                    <Tooltip
                      contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: '11px' }}
                    />
                    <Bar dataKey="energy" fill="#38bdf8" isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>
        </div>

        {/* Middle Column: Ranked Components List */}
        <div className="flex flex-col gap-2.5 lg:col-span-5 xl:col-span-3">
          <div
            data-testid="ranked-components-list"
            className="uk-panel p-3"
          >
            <div className="mb-2 flex items-center justify-between">
              <h2 className="text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                Components (worst first)
              </h2>
              <span className="text-[10px] text-slate-400">Click row</span>
            </div>
            <div className="flex flex-col gap-1.5">
              {rankedParts.map((p) => {
                const isFocused = activePart?.part_id === p.part_id
                const src = p.data_source_label || p.data_source
                return (
                  <button
                    key={p.part_id}
                    type="button"
                    data-testid={`component-row-${p.part_id}`}
                    onClick={() => handleManualPartSelect(p.part_id)}
                    className={`flex items-center justify-between gap-2 rounded-md border px-2 py-1.5 text-left text-xs transition ${
                      isFocused
                        ? 'border-sky-400 bg-sky-500/15 text-slate-100'
                        : 'border-slate-800 bg-slate-950/60 text-slate-300 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center gap-1.5 min-w-0">
                      <span
                        className="h-2 w-2 shrink-0 rounded-full"
                        style={{ backgroundColor: p.namur_color }}
                      />
                      <span className="truncate text-[11px] font-medium">{p.label}</span>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <DataSourceBadge source={src} />
                      <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 font-mono text-[10px]">
                        {p.namur_code} · {p.risk_ema.toFixed(0)}
                      </span>
                    </div>
                  </button>
                )
              })}
            </div>
          </div>

          <div className="uk-panel p-3 text-[11px] text-slate-400 flex flex-col gap-1">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-sky-300">
              NAMUR NE 107 Legend
            </div>
            <div className="grid grid-cols-2 gap-1 text-[10px]">
              <span><span className="text-emerald-400 font-bold">N</span> Normal (&lt;35)</span>
              <span><span className="text-yellow-400 font-bold">M</span> Maint. Req (35–55)</span>
              <span><span className="text-orange-400 font-bold">O</span> Out of Spec (55–80)</span>
              <span><span className="text-red-400 font-bold">F</span> Failure (&ge;80)</span>
            </div>
          </div>
        </div>

        {/* Right Column: Focused Component Cards */}
        <div className="lg:col-span-12 xl:col-span-4">
          <PartInspectorPanel
            part={activePart}
            dataSource={machineDataSource}
            baselineCoverage={machine.baseline_coverage}
            riskHistory={history}
          />
        </div>
      </div>
    </div>
  )
}
