import { useEffect, useRef, useState } from 'react'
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
  fetchMachine,
  fetchReplayFiles,
  inferDataSource,
  stopReplay,
  triggerReplayFile,
  triggerReplayPreset,
} from '../api/client'
import { BaselineCoverageBadge } from '../components/BaselineCoverageBadge'
import { DataSourceBadge } from '../components/DataSourceBadge'
import { MachineTwin3D } from '../components/MachineTwin3D'
import { NamurBadge } from '../components/NamurBadge'
import { PartInspectorPanel } from '../components/PartInspectorPanel'
import { useMachineStream } from '../hooks/useMachineStream'
import { useForgeStore } from '../store/useForgeStore'
import type { DataSourceKind } from '../types/forge'

interface RiskSample {
  t: string
  risk: number
}

const DEMO_STEPS: Array<{ preset: 'nominal' | 'inner' | 'outer' | 'ball'; caption: string }> = [
  {
    preset: 'nominal',
    caption:
      'Step 1/4 — Replaying N604.mat (400 W normal). Model trained on healthy 0/200 W data only (N600, N602); N604 was never seen in training.',
  },
  {
    preset: 'inner',
    caption:
      'Step 2/4 — Replaying I604.mat (400 W inner-race fault, unseen). Trained on healthy data only; watch spindle pulse red (NAMUR F).',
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

export function MachineTwinPage() {
  const { id } = useParams<{ id: string }>()
  const machineId = id ?? 'cnc_mill_01'
  const selectedPartId = useForgeStore((s) => s.selectedPartId)
  const setSelectedPartId = useForgeStore((s) => s.setSelectedPartId)
  const setSelectedMachineId = useForgeStore((s) => s.setSelectedMachineId)

  const [history, setHistory] = useState<RiskSample[]>([])
  const [replayMsg, setReplayMsg] = useState<string | null>(null)
  const [replayError, setReplayError] = useState<string | null>(null)
  const [activePreset, setActivePreset] = useState<string | null>(null)

  const [demoRunning, setDemoRunning] = useState(false)
  const [demoStepIdx, setDemoStepIdx] = useState(0)
  const [demoStepSec, setDemoStepSec] = useState(12)
  const demoTimerRef = useRef<number | null>(null)

  const [selectedFile, setSelectedFile] = useState('')
  const [howItWorksOpen, setHowItWorksOpen] = useState(false)

  useEffect(() => {
    setSelectedMachineId(machineId)
    setHistory([])
  }, [machineId, setSelectedMachineId])

  useEffect(() => {
    return () => {
      if (demoTimerRef.current !== null) window.clearTimeout(demoTimerRef.current)
    }
  }, [])

  const { data: polledMachine, isLoading, isError } = useQuery({
    queryKey: ['machine', machineId],
    queryFn: () => fetchMachine(machineId),
    refetchInterval: 2_500,
  })
  const { data: replayFiles = [] } = useQuery({
    queryKey: ['replay-files'],
    queryFn: fetchReplayFiles,
    staleTime: 60_000,
  })

  const { snapshot: streamMachine, connected: sseConnected } = useMachineStream(machineId)
  const machine = streamMachine ?? polledMachine

  const activePart =
    machine?.parts.find((p) => p.part_id === selectedPartId) ?? machine?.parts[0] ?? null
  const spindlePart = machine?.parts.find((p) => p.part_id === 'spindle') ?? activePart
  const replayMeta = spindlePart?.replay_meta ?? null

  useEffect(() => {
    if (!activePart) return
    setHistory((prev) => {
      const label = new Date().toLocaleTimeString([], { hour12: false })
      const next = [...prev, { t: label, risk: Number(activePart.risk_ema.toFixed(1)) }]
      return next.slice(-40)
    })
  }, [activePart?.part_id, activePart?.last_ts, activePart?.risk_ema])

  const runPreset = async (preset: 'nominal' | 'inner' | 'outer' | 'ball') => {
    setReplayError(null)
    setActivePreset(preset)
    setSelectedPartId('spindle')
    setReplayMsg(`Starting ${preset}…`)
    try {
      const res = await triggerReplayPreset(preset)
      setReplayMsg(`Replaying ${res.file} on ${res.machine_id}/spindle`)
    } catch (err) {
      setReplayMsg(null)
      setReplayError(err instanceof Error ? err.message : 'Replay request failed')
    }
  }

  const startDemo = () => {
    if (demoTimerRef.current !== null) window.clearTimeout(demoTimerRef.current)
    setDemoRunning(true)
    const advance = async (idx: number) => {
      setDemoStepIdx(idx)
      await runPreset(DEMO_STEPS[idx].preset)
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
    setActivePreset(null)
    setReplayMsg(null)
    setReplayError(null)
    try {
      await stopReplay()
    } catch {
      // ignore if backend already reset
    }
  }

  if (isLoading) return <div className="text-sm text-slate-400">Loading 3D twin…</div>
  if (isError || !machine) {
    return <div className="text-sm text-red-400">Machine &ldquo;{machineId}&rdquo; not found.</div>
  }

  const dataSource: DataSourceKind =
    spindlePart?.data_source === 'replay' ? 'replay' : inferDataSource(machine)

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-4">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-800 bg-slate-900/75 px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <div>
            <h1 className="text-xl font-bold text-slate-100">
              {machine.display_name || machine.machine_id}
            </h1>
            <p className="font-mono text-xs text-slate-400">
              {machine.machine_id} · baseline: {machine.baseline_state} ({machine.baseline_pct.toFixed(0)}%)
            </p>
          </div>
          <NamurBadge code={machine.namur_code} label={machine.namur_label} />
          <DataSourceBadge source={dataSource} />
          <BaselineCoverageBadge coverage={machine.baseline_coverage} />
        </div>

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={() => setHowItWorksOpen((v) => !v)}
            className="rounded border border-slate-700 bg-slate-800/80 px-2.5 py-1 text-xs font-medium text-slate-200 hover:border-cyan-400"
          >
            {howItWorksOpen ? 'Close Guide' : 'How This Works'}
          </button>
          <span
            className={`rounded border px-2 py-0.5 text-[11px] font-mono ${
              sseConnected
                ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                : 'border-slate-700 bg-slate-800 text-slate-400'
            }`}
          >
            {sseConnected ? 'SSE live' : 'polling'}
          </span>
          <div className="text-right">
            <div className="text-[11px] uppercase tracking-wider text-slate-400">
              Machine Risk Index
            </div>
            <div className="font-mono text-2xl font-bold text-slate-100">
              {machine.overall_risk.toFixed(1)}
            </div>
          </div>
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
              <strong>Data sources:</strong> Spindle can be driven by real HUST bearing recordings (
              <code>hust_bearing</code>, 51,200 Hz); all other parts use labeled <strong>simulated</strong> data.
            </li>
            <li>
              <strong>Zero-label training:</strong> Unsupervised per-part <code>IsolationForest</code> trained
              strictly on healthy windows (<code>N600.mat</code>, <code>N602.mat</code> at 0/200 W).
            </li>
            <li>
              <strong>Risk Index (0–100):</strong> Heuristic severity index calibrated from training{' '}
              <code>healthy_median</code> &amp; <code>healthy_iqr</code> — <strong>not a probability</strong>.
            </li>
            <li>
              <strong>Z-score attribution:</strong> Reports which features deviate most from baseline —{' '}
              <strong>not a fault-type classifier</strong>.
            </li>
            <li className="md:col-span-2 text-slate-400">
              <strong>Benchmarked HUST Pooled Primary (docs/benchmark.md, 150 s normal):</strong> AUROC{' '}
              <code>0.9663</code> [0.9125, 0.9978] · Window FAR <code>7.10%</code> · Fault Recall{' '}
              <code>93.37%</code> (<code>82/84</code> files; weakest <code>outer</code> at <code>80.17%</code>).
            </li>
          </ul>
        </div>
      )}

      {/* Demo Mode & Replay Controls */}
      <div className="flex flex-col gap-2 rounded-lg border border-slate-800 bg-slate-900/70 px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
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

          {/* Preset buttons + Pick a file */}
          <div className="flex flex-wrap items-center gap-2">
            {(['nominal', 'inner', 'outer', 'ball'] as const).map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => void runPreset(preset)}
                className={`rounded border px-2.5 py-1 text-xs font-medium capitalize ${
                  activePreset === preset
                    ? 'border-purple-400 bg-purple-500/30 text-purple-100'
                    : 'border-purple-500/40 bg-purple-500/10 text-purple-200 hover:bg-purple-500/20'
                }`}
              >
                {preset}
              </button>
            ))}

            <select
              aria-label="Pick a HUST file"
              value={selectedFile}
              onChange={async (e) => {
                const fn = e.target.value
                setSelectedFile(fn)
                if (!fn) return
                setReplayError(null)
                setSelectedPartId('spindle')
                setActivePreset(fn)
                try {
                  const res = await triggerReplayFile(fn)
                  setReplayMsg(`Replaying ${res.file} (${res.preset}) on ${res.machine_id}/spindle`)
                } catch (err) {
                  setReplayError(err instanceof Error ? err.message : 'File replay failed')
                }
              }}
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200"
            >
              <option value="">Pick a HUST file…</option>
              {replayFiles.map((f) => (
                <option key={f.file} value={f.file}>
                  {f.file} ({f.fault_type}, {f.bearing_model}, {f.load_w})
                </option>
              ))}
            </select>
          </div>
        </div>

        {/* Caption bar */}
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-300">
          <span>
            {demoRunning
              ? DEMO_STEPS[demoStepIdx].caption
              : replayMeta
                ? `Active file: ${replayMeta.file} (bearing ${replayMeta.bearing_model}, ${replayMeta.load_w}) · Baseline trained on: ${replayMeta.baseline_files.join(', ')}`
                : replayMsg ?? 'Click "Start Demo" or a preset to drive the spindle with real HUST bearing data.'}
          </span>
          {replayError && <span className="text-red-400">{replayError}</span>}
        </div>
      </div>

      {/* Part quick-select strip */}
      <div className="flex flex-wrap gap-2">
        {machine.parts.map((p) => {
          const isSel = activePart?.part_id === p.part_id
          return (
            <button
              key={p.part_id}
              type="button"
              onClick={() => setSelectedPartId(p.part_id)}
              className={`inline-flex items-center gap-2 rounded-md border px-3 py-1.5 text-xs font-medium transition ${
                isSel
                  ? 'border-cyan-400 bg-cyan-500/15 text-cyan-100'
                  : 'border-slate-800 bg-slate-900/70 text-slate-300 hover:border-slate-700'
              }`}
            >
              <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: p.namur_color }} />
              <span>{p.label}</span>
              <span className="font-mono text-slate-400">
                {p.namur_code} · {p.risk_ema.toFixed(0)} ({p.data_source})
              </span>
            </button>
          )
        })}
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="flex flex-col gap-4 lg:col-span-7">
          <MachineTwin3D
            machineId={machine.machine_id}
            parts={machine.parts}
            selectedPartId={activePart?.part_id ?? null}
            dataSource={dataSource}
            activePreset={activePreset}
            onSelectPart={(pid) => setSelectedPartId(pid)}
          />

          {/* Live HUST Waveform & FFT Spectrum */}
          <div
            data-testid="hust-evidence-panel"
            className="grid grid-cols-1 gap-3 rounded-lg border border-slate-800 bg-slate-900/75 p-4 md:grid-cols-2"
          >
            <div>
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wider text-slate-300">
                HUST bearing vibration (replayed real data)
              </h3>
              <p className="mb-2 text-[11px] text-slate-400">
                {replayMeta
                  ? `Recorded vibration excerpt from ${replayMeta.file}, window ${replayMeta.waveform_window_idx ?? 0} (1,024 samples @ 51.2 kHz)`
                  : 'Start a replay preset to view live HUST vibration'}
              </p>
              <div className="h-32 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={replayMeta?.waveform ?? []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="i" hide />
                    <YAxis stroke="#64748b" fontSize={10} />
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
              <h3 className="mb-1 text-xs font-semibold uppercase tracking-wider text-slate-300">
                Computed features per window
              </h3>
              <p className="mb-2 text-[11px] text-slate-400">
                {replayMeta
                  ? `Window ${replayMeta.window_idx ?? 0} · 5 FFT bands up to 25.6 kHz Nyquist`
                  : '5 FFT bands up to 25.6 kHz Nyquist'}
              </p>
              <div className="h-32 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={replayMeta?.fft_bands ?? []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                    <XAxis dataKey="band" stroke="#64748b" fontSize={10} />
                    <YAxis stroke="#64748b" fontSize={10} />
                    <Tooltip
                      contentStyle={{ backgroundColor: '#0f172a', borderColor: '#334155', fontSize: '11px' }}
                    />
                    <Bar dataKey="energy" fill="#a855f7" isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          <div className="rounded-lg border border-slate-800 bg-slate-900/75 p-4">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
              Live Risk Index Trend — {activePart?.label ?? 'Part'} (0–100 index, not probability)
            </h3>
            <div className="h-36 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={history}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="t" stroke="#64748b" fontSize={10} />
                  <YAxis domain={[0, 100]} stroke="#64748b" fontSize={10} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      borderColor: '#334155',
                      fontSize: '12px',
                    }}
                  />
                  <Line
                    type="monotone"
                    dataKey="risk"
                    stroke="#22d3ee"
                    strokeWidth={2}
                    dot={false}
                    isAnimationActive={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          </div>
        </div>

        <div className="lg:col-span-5">
          <PartInspectorPanel
            part={activePart}
            dataSource={dataSource}
            baselineCoverage={machine.baseline_coverage}
          />
        </div>
      </div>
    </div>
  )
}
