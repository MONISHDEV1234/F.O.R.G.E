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
  fetchRiskHistory,
  fetchScenarios,
  inferDataSource,
  setSimulatorOverrides,
  stopReplay,
  triggerReplayFile,
  triggerScenario,
} from '../api/client'
import { BaselineCoverageBadge } from '../components/BaselineCoverageBadge'
import { DataSourceBadge } from '../components/DataSourceBadge'
import { MachineAdminPanel } from '../components/MachineAdminPanel'
import { MachineTwin3D } from '../components/MachineTwin3D'
import { NamurBadge } from '../components/NamurBadge'
import { useMachineStream } from '../hooks/useMachineStream'
import { useForgeStore } from '../store/useForgeStore'
import { useHasRole } from '../store/useAuthStore'
import { getScenarioBadge } from '../config/scenarioSources'
import type { DataSourceKind, NamurCode, PartHealth } from '../types/forge'
import { buildOfflineSnapshot, OFFLINE_SCENARIOS } from '../utils/offlineSim'

interface RiskSample {
  t: string
  risk: number
}

const TREND_POINTS = 160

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

function ChartEmpty({ text }: { text: string }) {
  return (
    <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center rounded border border-dashed border-slate-800 bg-[#070b14]/80 px-3 text-center text-[10px] text-slate-500">
      {text}
    </div>
  )
}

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
  // Scenario injection and simulator overrides need the engineer role when auth is on.
  const canControl = useHasRole('engineer') || offlineSimMode
  const controlTitle = canControl ? undefined : 'Requires the engineer role'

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
  const [manageOpen, setManageOpen] = useState(false)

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

  // Reflect the scenario the backend is actually running (e.g. after a page reload or a
  // change made from another browser), unless the demo sequencer is driving it locally.
  const backendScenario = offlineSimMode ? undefined : (machine?.active_scenario ?? scenarioInfo?.active_scenario)
  useEffect(() => {
    if (backendScenario && !demoRunning) setSelectedScenario(backendScenario)
  }, [backendScenario, demoRunning])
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

  // Switching part used to keep plotting the previous part's samples. Start a fresh trend
  // per part and seed it with the last 10 minutes the backend has recorded.
  const activePartId = activePart?.part_id
  useEffect(() => {
    setHistory([])
    if (!activePartId || offlineSimMode) return
    let cancelled = false
    fetchRiskHistory(machineId, 10, activePartId, 120)
      .then((h) => {
        if (cancelled) return
        const seeded = (h.series[activePartId] ?? []).map((pt) => ({
          t: new Date(pt.ts * 1000).toLocaleTimeString([], { hour12: false }),
          risk: pt.risk,
        }))
        setHistory((prev) => [...seeded, ...prev].slice(-TREND_POINTS))
      })
      .catch(() => {
        // history is optional; the live stream still fills the chart
      })
    return () => {
      cancelled = true
    }
  }, [machineId, activePartId, offlineSimMode])

  useEffect(() => {
    if (!activePart) return
    setHistory((prev) => {
      const label = new Date().toLocaleTimeString([], { hour12: false })
      const next = [...prev, { t: label, risk: Number(activePart.risk_ema.toFixed(1)) }]
      return next.slice(-TREND_POINTS)
    })
    // Append one sample per new reading, not per re-render of the same snapshot.
    // eslint-disable-next-line react-hooks/exhaustive-deps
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
  // Badge follows what is live: "healthy" only replays recorded data once a replay is running.
  const liveReplayPart = machine.parts.find((p) => p.replay_meta?.active)
  const liveSource = liveReplayPart
    ? liveReplayPart.data_source_label ?? liveReplayPart.data_source
    : selectedScenario === 'healthy'
      ? 'simulated'
      : activeScenarioDef?.data_source
  const scenarioSourceLabel = getScenarioBadge(selectedScenario, offlineSimMode, liveSource)

  const machineDataSource: DataSourceKind = offlineSimMode
    ? 'simulated'
    : activePart?.data_source_label === 'real replay' || activePart?.data_source === 'replay'
      ? 'real replay'
      : inferDataSource(machine)

  const headline = buildStatusHeadline(machine.parts, machine.baseline_state)

  return (
    <div className="mx-auto flex w-full max-w-[1600px] flex-col gap-2">
      {/* Drawers (How This Works / Advanced Engineer) */}
      {howItWorksOpen && (
        <div
          data-testid="how-it-works-drawer"
          className="uk-panel p-3 text-xs text-slate-300"
        >
          <div className="mb-1 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-sky-300">How F.O.R.G.E. v4.0 Works</h3>
            <button type="button" onClick={() => setHowItWorksOpen(false)} className="text-xs text-slate-400 hover:text-slate-200">Close</button>
          </div>
          <ul className="grid grid-cols-1 gap-1 md:grid-cols-2">
            <li>
              <strong>Data sources:</strong> Spindle uses real <strong>HUST</strong> (51.2 kHz); Drive Motor uses <strong>MaFaulDa</strong> (UFRJ, 50 kHz; normal, imbalance &amp; horizontal misalignment only — no license stated on source page, does not cover bearing faults or vertical misalignment); Tool &amp; Holder uses <strong>UCI AI4I 2020</strong> (published synthetic); others are <strong>SIMULATED</strong>.
            </li>
            <li>
              <strong>Zero-label training:</strong> Unsupervised per-part <code>IsolationForest</code> trained on healthy windows only. Risk Index (0–100) is a severity index, <strong>not a probability</strong>.
            </li>
          </ul>
        </div>
      )}

      {advancedOpen && (
        <div
          data-testid="advanced-drawer"
          className="uk-panel border-amber-500/40 p-3 text-xs text-slate-200 flex flex-col gap-2"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
            <span className="font-semibold text-amber-300">Advanced / Engineer Controls</span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                data-testid="offline-sim-toggle"
                onClick={() => setOfflineSimMode(!offlineSimMode)}
                className={`rounded border px-2 py-0.5 text-xs font-semibold ${
                  offlineSimMode ? 'border-amber-400 bg-amber-500/20 text-amber-200' : 'border-slate-700 bg-slate-800 text-slate-300'
                }`}
              >
                Offline-sim mode: {offlineSimMode ? 'ON' : 'OFF'}
              </button>
              {!offlineSimMode && (
                <button
                  type="button"
                  onClick={() => void clearSimulatorOverrides(machineId)}
                  className="rounded border border-slate-700 bg-slate-800 px-2 py-0.5 text-xs text-slate-200"
                >
                  Clear Overrides
                </button>
              )}
              <button type="button" onClick={() => setAdvancedOpen(false)} className="text-xs text-slate-400">Close</button>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
            {[
              { key: 'spindle_vib_rms', label: 'Spindle Vib', min: 0.1, max: 2.5, step: 0.05 },
              { key: 'motor_temp', label: 'Motor °C', min: 40, max: 130, step: 1 },
              { key: 'motor_current', label: 'Motor A', min: 5, max: 25, step: 0.5 },
              { key: 'cutting_force', label: 'Cut N', min: 150, max: 700, step: 10 },
              { key: 'coolant_flow', label: 'Cool L/m', min: 0.5, max: 20, step: 0.5 },
              { key: 'cabinet_temp', label: 'Cab °C', min: 25, max: 95, step: 1 },
              { key: 'power_draw', label: 'Power kW', min: 3, max: 20, step: 0.5 },
            ].map((s) => (
              <label key={s.key} className="flex flex-col gap-0.5 rounded border border-slate-800 bg-slate-950/60 p-1.5">
                <div className="flex justify-between font-mono text-[10px]">
                  <span className="text-slate-300">{s.label}</span>
                  <span className="text-sky-300">{manualSliders[s.key]}</span>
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

      {/* 2-Column Cockpit Layout: Left Sidebar + Right Main */}
      <div className="grid grid-cols-1 gap-2.5 lg:grid-cols-12">
        {/* LEFT SIDEBAR: Machine Info + Risk Gauge + Scenario Controls + Ranked Components */}
        <div className="flex flex-col gap-2.5 lg:col-span-4 xl:col-span-3">
          {/* Machine Header & Status Headline */}
          <div className="uk-panel p-3 flex flex-col gap-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-bold text-slate-100 truncate">
                {machine.display_name || machine.machine_id}
              </span>
              <span
                className={`rounded border px-1.5 py-0.5 text-[10px] font-mono ${
                  offlineSimMode
                    ? 'border-amber-500/40 bg-amber-500/10 text-amber-300'
                    : sseConnected
                      ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                      : 'border-slate-700 bg-slate-800 text-slate-400'
                }`}
              >
                {offlineSimMode ? 'offline-sim' : sseConnected ? 'LIVE' : 'polling'}
              </span>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-1 text-[10px] font-mono text-slate-400">
              <span>{machine.machine_id} · {machine.machine_type}</span>
              <BaselineCoverageBadge coverage={machine.baseline_coverage} />
            </div>
            {machine.baseline_state !== 'active' && !offlineSimMode && (
              <div data-testid="baseline-progress" className="flex flex-col gap-1">
                <div className="flex justify-between text-[10px] text-blue-200">
                  <span>Learning healthy baseline</span>
                  <span className="font-mono">{machine.baseline_pct.toFixed(0)}%</span>
                </div>
                <div className="h-1 overflow-hidden rounded bg-slate-800">
                  <div className="h-full bg-blue-400 transition-all" style={{ width: `${machine.baseline_pct}%` }} />
                </div>
              </div>
            )}
            <div className="flex items-start gap-2 border-t border-slate-800/80 pt-1.5">
              <NamurBadge code={machine.namur_code} label={machine.namur_label} />
              <h1
                data-testid="status-headline"
                className={`text-xs font-bold leading-snug ${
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
            <div className="flex items-center gap-1.5 pt-0.5">
              <button
                type="button"
                onClick={() => setAdvancedOpen((v) => !v)}
                disabled={!canControl}
                title={controlTitle}
                className="flex-1 rounded border border-slate-700 bg-slate-900/80 px-2 py-1 text-[10px] font-medium text-slate-200 hover:border-sky-400"
              >
                {advancedOpen ? 'Close Engineer' : 'Advanced / engineer'}
              </button>
              {!offlineSimMode && (
                <button
                  type="button"
                  data-testid="manage-machine-toggle"
                  onClick={() => setManageOpen((v) => !v)}
                  className="flex-1 rounded border border-slate-700 bg-slate-900/80 px-2 py-1 text-[10px] font-medium text-slate-200 hover:border-sky-400"
                >
                  {manageOpen ? 'Close manage' : 'Manage'}
                </button>
              )}
              <button
                type="button"
                onClick={() => setHowItWorksOpen((v) => !v)}
                className="flex-1 rounded border border-slate-700 bg-slate-900/80 px-2 py-1 text-[10px] font-medium text-slate-200 hover:border-sky-400"
              >
                {howItWorksOpen ? 'Close Guide' : 'How This Works'}
              </button>
            </div>
          </div>

          {manageOpen && !offlineSimMode && (
            <MachineAdminPanel machine={machine} onClose={() => setManageOpen(false)} />
          )}

          {/* Scenario & Demo Controls */}
          <div className="uk-panel p-3 flex flex-col gap-2">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                Scenario Control
              </span>
              <span
                data-testid="scenario-source-badge"
                className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${
                  scenarioSourceLabel.includes('real')
                    ? 'border-purple-400/50 bg-purple-500/15 text-purple-200'
                    : scenarioSourceLabel.includes('published')
                      ? 'border-amber-400/50 bg-amber-500/15 text-amber-200'
                      : 'border-slate-500/50 bg-slate-700/60 text-slate-200'
                }`}
              >
                {scenarioSourceLabel}
              </span>
            </div>

            <select
              data-testid="scenario-select"
              aria-label="Scenario"
              value={selectedScenario}
              onChange={(e) => void runScenario(e.target.value)}
              disabled={!canControl}
              title={controlTitle}
              className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs font-medium text-slate-100"
            >
              {scenarios.map((sc) => (
                <option key={sc.id} value={sc.id}>
                  {sc.label}
                </option>
              ))}
              {hasLiveNode && <option value="live">Live source (edge ingest)</option>}
            </select>

            {!offlineSimMode && (
              <select
                aria-label="Pick a HUST file"
                value={selectedFile}
                disabled={!canControl}
                title={controlTitle}
                onChange={async (e) => {
                  const fn = e.target.value
                  setSelectedFile(fn)
                  if (!fn) return
                  setReplayError(null)
                  setAutoFocusPaused(false)
                  try {
                    const res = await triggerReplayFile(fn)
                    setSelectedScenario(res.preset)
                    setReplayMsg(`Replaying ${res.file} (${res.preset})`)
                  } catch (err) {
                    setReplayError(err instanceof Error ? err.message : 'File replay failed')
                  }
                }}
                className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-300"
              >
                <option value="">Pick a HUST file…</option>
                {replayFiles.map((f) => (
                  <option key={f.file} value={f.file}>
                    {f.file} ({f.fault_type}, {f.bearing_model}, {f.load_w})
                  </option>
                ))}
              </select>
            )}

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={startDemo}
                disabled={demoRunning || !canControl}
                title={controlTitle}
                className="flex-1 rounded bg-sky-500 px-2 py-1 text-[11px] font-bold text-slate-950 hover:bg-sky-400 disabled:opacity-50"
              >
                {demoRunning ? `Demo (${demoStepIdx + 1}/4)…` : 'Start Demo'}
              </button>
              <button
                type="button"
                onClick={stopAndReset}
                disabled={!canControl}
                title={controlTitle}
                className="rounded border border-slate-700 bg-slate-800 px-2 py-1 text-[11px] font-semibold text-slate-200 hover:border-red-400"
              >
                Reset
              </button>
              <select
                value={demoStepSec}
                onChange={(e) => setDemoStepSec(Number(e.target.value))}
                aria-label="Demo step duration"
                className="rounded border border-slate-700 bg-slate-950 px-1 py-1 text-[11px] text-slate-200"
              >
                <option value={5}>5s</option>
                <option value={12}>12s</option>
                <option value={18}>18s</option>
              </select>
            </div>
            {!canControl && (
              <p data-testid="role-notice" className="text-[10px] leading-tight text-amber-300/90">
                View only: scenario controls need the engineer role.
              </p>
            )}
            {(replayMsg || replayError || demoRunning || selectedScenario === 'unbalance' || selectedScenario === 'misalignment') && (
              <p className={`text-[10px] leading-tight ${replayError ? 'text-red-400' : 'text-slate-400'}`}>
                {demoRunning
                  ? DEMO_STEPS[demoStepIdx].caption
                  : replayError ??
                    (selectedScenario === 'unbalance' || selectedScenario === 'misalignment'
                      ? `${replayMsg ? replayMsg + ' · ' : ''}Not reliably detected by the current features (see docs/benchmark.md)`
                      : replayMsg)}
              </p>
            )}
          </div>

          {/* Ranked Components List (worst first) */}
          <div data-testid="ranked-components-list" className="uk-panel p-3 flex-1">
            <div className="mb-1.5 flex items-center justify-between">
              <h2 className="text-[10px] font-semibold uppercase tracking-wider text-slate-300">
                Components (worst first)
              </h2>
              <span className="text-[10px] text-slate-500">Click row</span>
            </div>
            <div className="flex flex-col gap-1">
              {rankedParts.map((p) => {
                const isFocused = activePart?.part_id === p.part_id
                const src = p.data_source_label || p.data_source
                return (
                  <button
                    key={p.part_id}
                    type="button"
                    data-testid={`component-row-${p.part_id}`}
                    onClick={() => handleManualPartSelect(p.part_id)}
                    className={`flex items-center justify-between gap-1.5 rounded border px-2 py-1 text-left transition ${
                      isFocused
                        ? 'border-sky-400 bg-sky-500/15 text-slate-100'
                        : 'border-slate-800 bg-slate-950/60 text-slate-300 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center gap-1.5 min-w-0">
                      <span className="h-2 w-2 shrink-0 rounded-full" style={{ backgroundColor: p.namur_color }} />
                      <span className="truncate text-[11px] font-medium">{p.label}</span>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <DataSourceBadge source={src} />
                      <span className="rounded border border-slate-700 bg-slate-900 px-1 py-0.5 font-mono text-[10px]">
                        {p.namur_code}·{p.risk_ema.toFixed(0)}
                      </span>
                    </div>
                  </button>
                )
              })}
            </div>
          </div>
        </div>

        {/* RIGHT MAIN COCKPIT: Top Per-Component KPI Cards -> Wide 3D Twin -> Bottom Waveform & FFT */}
        <div className="flex flex-col gap-2.5 lg:col-span-8 xl:col-span-9">
          {/* Top Per-Component KPI & Explanation Strip */}
          {activePart && (
            <div
              data-testid="part-inspector-panel"
              data-part-id={activePart.part_id}
              data-namur={activePart.namur_code}
              className="grid grid-cols-1 gap-2 md:grid-cols-12"
            >
              {/* Risk Index + Explanation + What To Do (4 cols) */}
              <div className="uk-panel p-2.5 md:col-span-5 flex flex-col justify-between gap-1.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 min-w-0">
                    <span className="font-bold text-sm text-slate-100">{activePart.label}</span>
                    <DataSourceBadge source={activePart.data_source_label || activePart.data_source || machineDataSource} />
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <NamurBadge code={activePart.namur_code} label={activePart.namur_label} />
                    <span className="rounded border border-sky-500/40 bg-sky-500/10 px-2 py-0.5 font-mono text-xs font-bold text-sky-300">
                      Risk {activePart.risk_ema.toFixed(1)}
                    </span>
                  </div>
                </div>
                <p className="text-[11px] leading-snug text-slate-300 line-clamp-2">
                  {activePart.explanation}
                </p>
                {activePart.recommendation && (
                  <p className="text-[11px] leading-snug text-sky-300 truncate" data-testid="part-recommendation">
                    <strong>What to do:</strong> {activePart.recommendation}
                  </p>
                )}
              </div>

              {/* 4 Focused Sensor/Feature KPI Cards (2x2 grid in 4 cols) */}
              <div className="grid grid-cols-2 gap-2 md:col-span-4">
                {(activePart.baseline_bands && activePart.baseline_bands.length > 0
                  ? activePart.baseline_bands.slice(0, 4).map((b) => ({
                      name: b.sensor,
                      val: b.value.toFixed(2),
                      sub: `${b.mean.toFixed(2)}±${(2 * b.std).toFixed(2)}`,
                      z: `${b.z_score >= 0 ? '+' : ''}${b.z_score.toFixed(1)}σ`,
                      alert: Math.abs(b.z_score) >= 3,
                    }))
                  : Object.entries(activePart.sensors).slice(0, 4).map(([k, v]) => ({
                      name: k,
                      val: Number(v).toFixed(2),
                      sub: 'baseline collecting',
                      z: '—',
                      alert: false,
                    }))
                ).map((kpi) => (
                  <div key={kpi.name} className="uk-panel px-2.5 py-1.5 flex flex-col justify-between">
                    <div className="flex items-center justify-between gap-1">
                      <span className="truncate text-[10px] uppercase tracking-wider text-slate-400">{kpi.name}</span>
                      <span className={`font-mono text-[10px] ${kpi.alert ? 'text-amber-300 font-bold' : 'text-slate-400'}`}>
                        {kpi.z}
                      </span>
                    </div>
                    <div className="flex items-baseline justify-between gap-1">
                      <span className="font-mono text-lg font-bold text-slate-100">{kpi.val}</span>
                      <span className="text-[9px] font-mono text-slate-500">{kpi.sub}</span>
                    </div>
                  </div>
                ))}
              </div>

              {/* Features Deviating Most (3 cols) */}
              <div className="uk-panel p-2.5 md:col-span-3 flex flex-col justify-between">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-300">
                    Features Deviating Most
                  </span>
                  <span className="text-[9px] text-slate-500">σ vs baseline</span>
                </div>
                <div className="flex flex-col gap-1 mt-1">
                  {(activePart.attribution?.contributions ?? []).slice(0, 3).map((c) => (
                    <div key={c.sensor} className="flex flex-col gap-0.5">
                      <div className="flex justify-between text-[10px] font-mono">
                        <span className="truncate text-slate-200">{c.sensor}</span>
                        <span className="text-sky-300 shrink-0">
                          {c.z_score >= 0 ? `+${c.z_score.toFixed(1)}σ` : `${c.z_score.toFixed(1)}σ`}
                        </span>
                      </div>
                      <div className="h-1 w-full overflow-hidden rounded bg-slate-800">
                        <div className="h-full bg-sky-400" style={{ width: `${Math.min(100, Math.max(5, c.share_pct))}%` }} />
                      </div>
                    </div>
                  ))}
                  {(!activePart.attribution || activePart.attribution.contributions.length === 0) && (
                    <span className="text-[10px] text-slate-500">Collecting baseline…</span>
                  )}
                </div>
              </div>
            </div>
          )}

          {/* Center Wide 3D Digital Twin */}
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

          {/* Bottom Telemetry / Waveform & FFT History */}
          <div
            data-testid="hust-evidence-panel"
            className="uk-panel grid grid-cols-1 gap-3 p-2.5 md:grid-cols-3"
          >
            <div>
              <h3 className="text-[10px] font-semibold uppercase tracking-wider text-slate-300">
                {offlineSimMode
                  ? 'Vibration waveform (SIMULATED PLAYBACK — scripted)'
                  : 'Vibration waveform (replayed real data)'}
              </h3>
              <p className="mb-1 truncate text-[10px] text-slate-400">
                {offlineSimMode
                  ? 'Scripted offline playback — not live model output'
                  : replayMeta && replayMeta.waveform.length > 0
                    ? `${replayMeta.file} · win ${replayMeta.waveform_window_idx ?? 0} @ ${replayMeta.fs_label ?? '51.2 kHz'}`
                    : 'Select Bearing wear / Unbalance to view waveform'}
              </p>
              <div className="relative h-20 w-full">
                {(replayMeta?.waveform.length ?? 0) === 0 && <ChartEmpty text="No replay running — pick a bearing-wear or unbalance scenario" />}
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={replayMeta?.waveform ?? []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="i" hide />
                    <YAxis stroke="#64748b" fontSize={9} width={26} />
                    <Line type="monotone" dataKey="v" stroke="#38bdf8" strokeWidth={1.5} dot={false} isAnimationActive={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div>
              <h3 className="text-[10px] font-semibold uppercase tracking-wider text-slate-300">
                Computed features per window
              </h3>
              <p className="mb-1 truncate text-[10px] text-slate-400">
                {replayMeta && replayMeta.fft_bands.length > 0
                  ? `Win ${replayMeta.window_idx ?? 0} · 5 FFT bands (${replayMeta.nyquist_label ?? '25.6 kHz'})`
                  : '5 FFT bands up to Nyquist'}
              </p>
              <div className="relative h-20 w-full">
                {(replayMeta?.fft_bands.length ?? 0) === 0 && <ChartEmpty text="FFT bands appear while recorded vibration data replays" />}
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={replayMeta?.fft_bands ?? []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="band" stroke="#64748b" fontSize={9} />
                    <YAxis stroke="#64748b" fontSize={9} width={26} />
                    <Tooltip contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: '11px' }} />
                    <Bar dataKey="energy" fill="#38bdf8" isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div>
              <h3 className="text-[10px] font-semibold uppercase tracking-wider text-slate-300">
                Live Risk Trend — {activePart?.label ?? 'Part'}
              </h3>
              <p className="mb-1 text-[10px] text-slate-400">
                0–100 severity index (not probability)
              </p>
              <div className="relative h-20 w-full">
                {history.length === 0 && <ChartEmpty text="Waiting for the first scored reading" />}
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={history}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="t" hide />
                    <YAxis domain={[0, 100]} stroke="#64748b" fontSize={9} width={26} />
                    <Line type="monotone" dataKey="risk" stroke={activePart?.namur_color || '#38bdf8'} strokeWidth={2} dot={false} isAnimationActive={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
