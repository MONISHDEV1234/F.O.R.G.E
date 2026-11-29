import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { fetchMachine, inferDataSource, triggerReplayPreset } from '../api/client'
import { BaselineCoverageBadge } from '../components/BaselineCoverageBadge'
import { DataSourceBadge } from '../components/DataSourceBadge'
import { MachineTwin3D } from '../components/MachineTwin3D'
import { NamurBadge } from '../components/NamurBadge'
import { PartInspectorPanel } from '../components/PartInspectorPanel'
import { useMachineStream } from '../hooks/useMachineStream'
import { useForgeStore } from '../store/useForgeStore'

interface RiskSample {
  t: string
  risk: number
}

export function MachineTwinPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const machineId = id ?? 'cnc_mill_01'
  const selectedPartId = useForgeStore((s) => s.selectedPartId)
  const setSelectedPartId = useForgeStore((s) => s.setSelectedPartId)
  const setSelectedMachineId = useForgeStore((s) => s.setSelectedMachineId)
  const [history, setHistory] = useState<RiskSample[]>([])
  const [replayMsg, setReplayMsg] = useState<string | null>(null)
  const [replayError, setReplayError] = useState<string | null>(null)

  useEffect(() => {
    setSelectedMachineId(machineId)
    setHistory([])
  }, [machineId, setSelectedMachineId])

  const { data: polledMachine, isLoading, isError } = useQuery({
    queryKey: ['machine', machineId],
    queryFn: () => fetchMachine(machineId),
    refetchInterval: 3_000,
  })
  const { snapshot: streamMachine, connected: sseConnected } = useMachineStream(machineId)
  const machine = streamMachine ?? polledMachine

  const activePart =
    machine?.parts.find((p) => p.part_id === selectedPartId) ?? machine?.parts[0] ?? null

  useEffect(() => {
    if (!activePart) return
    setHistory((prev) => {
      const label = new Date().toLocaleTimeString([], { hour12: false })
      const next = [...prev, { t: label, risk: Number(activePart.risk_ema.toFixed(1)) }]
      return next.slice(-40)
    })
  }, [activePart?.part_id, activePart?.last_ts, activePart?.risk_ema])

  if (isLoading) return <div className="text-sm text-slate-400">Loading 3D twin…</div>
  if (isError || !machine) {
    return <div className="text-sm text-red-400">Machine &ldquo;{machineId}&rdquo; not found.</div>
  }

  const dataSource = inferDataSource(machine)

  return (
    <div className="mx-auto flex w-full max-w-7xl flex-col gap-4">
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

        <div className="flex items-center gap-4">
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

      {/* HUST 6206 Replay Presets (0/200 W baseline -> 400 W replay) */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-900/60 px-4 py-2">
        <span className="text-xs text-slate-300">
          HUST 6206 Replay Presets (baseline 0/200 W → replay 400 W):
        </span>
        <div className="flex flex-wrap items-center gap-2">
          {(['nominal', 'inner', 'outer', 'ball'] as const).map((preset) => (
            <button
              key={preset}
              type="button"
              onClick={async () => {
                setReplayError(null)
                setReplayMsg(`Starting ${preset}…`)
                try {
                  const res = await triggerReplayPreset(preset)
                  setReplayMsg(`Replaying ${res.file} on ${res.machine_id}`)
                  if (machineId !== res.machine_id) {
                    navigate(`/machines/${encodeURIComponent(res.machine_id)}`)
                    setSelectedPartId('bearing')
                  }
                } catch (err) {
                  setReplayMsg(null)
                  setReplayError(err instanceof Error ? err.message : 'Replay request failed')
                }
              }}
              className="rounded border border-purple-500/40 bg-purple-500/10 px-2.5 py-1 text-xs font-medium capitalize text-purple-200 hover:bg-purple-500/20"
            >
              {preset}
            </button>
          ))}
          {replayMsg && <span className="text-xs text-slate-400">{replayMsg}</span>}
          {replayError && <span className="text-xs text-red-400">{replayError}</span>}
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
                {p.namur_code} · {p.risk_ema.toFixed(0)}
              </span>
            </button>
          )
        })}
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="flex flex-col gap-4 lg:col-span-7">
          <MachineTwin3D
            parts={machine.parts}
            selectedPartId={activePart?.part_id ?? null}
            onSelectPart={(pid) => setSelectedPartId(pid)}
          />

          <div className="rounded-lg border border-slate-800 bg-slate-900/75 p-4">
            <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
              Live Risk Index Trend — {activePart?.label ?? 'Part'} (0–100 index, not probability)
            </h3>
            <div className="h-44 w-full">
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
