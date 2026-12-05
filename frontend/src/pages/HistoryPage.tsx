import { useEffect, useMemo, useState } from 'react'
import { keepPreviousData, useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { downloadCsv, fetchAlertPage, fetchChannels, fetchMachines, fetchRiskHistory, fetchTelemetryHistory } from '../api/client'
import { NamurBadge } from '../components/NamurBadge'
import { CHART_INK, partColor, partLabel, PART_ORDER } from '../config/chartColors'
import { useForgeStore } from '../store/useForgeStore'
import type { NamurCode } from '../types/forge'

const RANGES = [
  { label: '15 min', minutes: 15 },
  { label: '1 h', minutes: 60 },
  { label: '6 h', minutes: 360 },
  { label: '24 h', minutes: 1440 },
  { label: '7 d', minutes: 10080 },
] as const

const NAMUR_THRESHOLDS: Array<{ y: number; code: NamurCode }> = [
  { y: 35, code: 'M' },
  { y: 55, code: 'O' },
  { y: 80, code: 'F' },
]

const PAGE_SIZE = 50

function formatTick(tsMs: number, minutes: number): string {
  const d = new Date(tsMs)
  if (minutes <= 15) return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
  if (minutes <= 360) return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false })
  return d.toLocaleString([], { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false })
}

/** Evenly spaced ticks across the selected range (recharts picks too few on a time scale). */
function rangeTicks(range: { from: number; to: number } | undefined, count = 7): number[] | undefined {
  if (!range) return undefined
  const start = range.from * 1000
  const step = (range.to * 1000 - start) / (count - 1)
  return Array.from({ length: count }, (_, i) => Math.round(start + i * step))
}

function formatFull(tsMs: number): string {
  return new Date(tsMs).toLocaleString([], {
    year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  })
}

function sortParts(ids: string[]): string[] {
  return [...ids].sort((a, b) => {
    const ia = PART_ORDER.indexOf(a)
    const ib = PART_ORDER.indexOf(b)
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b)
  })
}

function Panel({ title, subtitle, children, action }: { title: string; subtitle?: string; children: React.ReactNode; action?: React.ReactNode }) {
  return (
    <section className="uk-panel flex flex-col gap-3 p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-slate-100">{title}</h2>
          {subtitle && <p className="text-xs text-slate-400">{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  )
}

function EmptyChart({ message }: { message: string }) {
  return (
    <div className="flex h-56 items-center justify-center rounded border border-dashed border-slate-800 text-center text-xs text-slate-500">
      <p className="max-w-sm px-4">{message}</p>
    </div>
  )
}

const selectClass =
  'rounded border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-100 focus:border-sky-400 focus:outline-none'

export function HistoryPage() {
  const selectedMachineId = useForgeStore((s) => s.selectedMachineId)
  const [machineId, setMachineId] = useState(selectedMachineId)
  const [minutes, setMinutes] = useState<number>(60)
  const [partId, setPartId] = useState('')
  const [channel, setChannel] = useState('')
  const [states, setStates] = useState<string[]>([])
  const [exportError, setExportError] = useState<string | null>(null)

  const exportCsv = (path: string, filename: string) => {
    setExportError(null)
    downloadCsv(path, filename).catch((err) => setExportError(err instanceof Error ? err.message : 'Download failed'))
  }

  const { data: machines = [] } = useQuery({ queryKey: ['machines'], queryFn: fetchMachines, refetchInterval: 10_000 })
  const machine = machines.find((m) => m.machine_id === machineId)
  const partIds = useMemo(() => sortParts((machine?.parts ?? []).map((p) => p.part_id)), [machine])

  useEffect(() => {
    if (machines.length && !machine) setMachineId(machines[0].machine_id)
  }, [machines, machine])

  const risk = useQuery({
    queryKey: ['risk-history', machineId, minutes, partId],
    queryFn: () => fetchRiskHistory(machineId, minutes, partId || undefined),
    enabled: !!machine,
    refetchInterval: 15_000,
    placeholderData: keepPreviousData,
  })

  const { data: channels = [] } = useQuery({
    queryKey: ['channels', machineId],
    queryFn: () => fetchChannels(machineId),
    enabled: !!machine,
    staleTime: 60_000,
  })
  const visibleChannels = useMemo(
    () => channels.filter((c) => !partId || c.part_id === partId),
    [channels, partId],
  )
  useEffect(() => {
    if (visibleChannels.length && !visibleChannels.some((c) => c.channel === channel)) {
      setChannel(visibleChannels[0].channel)
    }
  }, [visibleChannels, channel])

  const telemetry = useQuery({
    queryKey: ['telemetry-history', machineId, channel, minutes],
    queryFn: () => fetchTelemetryHistory(machineId, channel, minutes),
    enabled: !!machine && !!channel,
    refetchInterval: 15_000,
    placeholderData: keepPreviousData,
  })

  const since = useMemo(() => Date.now() / 1000 - minutes * 60, [minutes])
  const alerts = useInfiniteQuery({
    queryKey: ['alert-page', machineId, partId, states.join(','), minutes],
    queryFn: ({ pageParam }) =>
      fetchAlertPage({ machineId, partId: partId || undefined, states, since, limit: PAGE_SIZE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last) => (last.offset + last.alerts.length < last.total ? last.offset + last.alerts.length : undefined),
    enabled: !!machineId,
    refetchInterval: 10_000,
  })
  const alertRows = alerts.data?.pages.flatMap((p) => p.alerts) ?? []
  const alertTotal = alerts.data?.pages[0]?.total ?? 0

  // Pivot {part: points[]} into recharts rows keyed by timestamp.
  const riskParts = useMemo(() => sortParts(Object.keys(risk.data?.series ?? {})), [risk.data])
  const riskRows = useMemo(() => {
    const byTs = new Map<number, Record<string, number>>()
    for (const [pid, pts] of Object.entries(risk.data?.series ?? {})) {
      for (const p of pts) {
        const key = Math.round(p.ts * 1000)
        const row = byTs.get(key) ?? { t: key }
        row[pid] = p.risk
        byTs.set(key, row)
      }
    }
    return [...byTs.values()].sort((a, b) => a.t - b.t)
  }, [risk.data])

  const telemetryRows = useMemo(
    () => (telemetry.data?.points ?? []).map((p) => ({ t: p.ts * 1000, mean: p.mean, band: [p.min, p.max] as [number, number] })),
    [telemetry.data],
  )

  const toggleState = (code: string) =>
    setStates((prev) => (prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]))

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-4">
      <div>
        <h1 className="text-2xl font-bold text-slate-100">History &amp; Trends</h1>
        <p className="text-sm text-slate-400">
          Risk index per part, sensor trends and persisted NAMUR O/F alerts. The risk index is a 0–100 severity
          index, not a probability.
        </p>
      </div>

      <div data-testid="history-filters" className="uk-panel flex flex-wrap items-center gap-3 p-3">
        <label className="flex items-center gap-2 text-xs text-slate-400">
          Machine
          <select aria-label="Machine" value={machineId} onChange={(e) => { setMachineId(e.target.value); setPartId('') }} className={selectClass}>
            {machines.map((m) => (
              <option key={m.machine_id} value={m.machine_id}>{m.display_name || m.machine_id}</option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 text-xs text-slate-400">
          Part
          <select aria-label="Part" value={partId} onChange={(e) => setPartId(e.target.value)} className={selectClass}>
            <option value="">All parts</option>
            {partIds.map((p) => (
              <option key={p} value={p}>{partLabel(p)}</option>
            ))}
          </select>
        </label>
        <div role="group" aria-label="Time range" className="flex overflow-hidden rounded border border-slate-700">
          {RANGES.map((r) => (
            <button
              key={r.minutes}
              type="button"
              aria-pressed={minutes === r.minutes}
              onClick={() => setMinutes(r.minutes)}
              className={`px-2.5 py-1.5 text-xs ${minutes === r.minutes ? 'bg-sky-500/20 text-sky-200' : 'bg-slate-950 text-slate-400 hover:text-slate-200'}`}
            >
              {r.label}
            </button>
          ))}
        </div>
      </div>

      {exportError && <p role="alert" className="text-xs text-red-400">{exportError}</p>}

      <Panel
        title="Risk index by part"
        action={
          <button
            type="button"
            disabled={!machine}
            onClick={() => {
              const part = partId ? `&part_id=${encodeURIComponent(partId)}` : ''
              exportCsv(`/api/history/${encodeURIComponent(machineId)}/risk.csv?minutes=${minutes}${part}`, `forge-risk-${machineId}.csv`)
            }}
            className="rounded border border-slate-700 px-2 py-1 text-xs text-slate-300 hover:border-sky-400"
          >
            Export CSV
          </button>
        }
        subtitle={risk.data ? `Bucketed to ${risk.data.bucket_s} s · dashed lines mark NAMUR M / O / F thresholds` : undefined}
      >
        {risk.isError ? (
          <EmptyChart message="Could not load risk history." />
        ) : riskRows.length === 0 ? (
          <EmptyChart message={risk.isLoading ? 'Loading…' : 'No risk history in this range yet. Parts record a point every few seconds once their baseline is active.'} />
        ) : (
          <div className="h-64" data-testid="risk-chart">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={riskRows} margin={{ top: 8, right: 24, bottom: 4, left: 0 }}>
                <CartesianGrid stroke={CHART_INK.grid} vertical={false} />
                <XAxis
                  dataKey="t"
                  type="number"
                  scale="time"
                  domain={risk.data ? [risk.data.from * 1000, risk.data.to * 1000] : ['dataMin', 'dataMax']}
                  minTickGap={48}
                  ticks={rangeTicks(risk.data)}
                  tickFormatter={(v) => formatTick(v, minutes)}
                  stroke={CHART_INK.axis}
                  tick={{ fontSize: 11, fill: CHART_INK.muted }}
                />
                <YAxis domain={[0, 100]} ticks={[0, 35, 55, 80, 100]} stroke={CHART_INK.axis} tick={{ fontSize: 11, fill: CHART_INK.muted }} width={36} />
                {NAMUR_THRESHOLDS.map((th) => (
                  <ReferenceLine
                    key={th.code}
                    y={th.y}
                    stroke={CHART_INK.axis}
                    strokeDasharray="4 4"
                    label={{ value: th.code, position: 'right', fill: CHART_INK.muted, fontSize: 11 }}
                  />
                ))}
                <Tooltip
                  cursor={{ stroke: CHART_INK.muted, strokeWidth: 1 }}
                  contentStyle={{ background: '#0b1220', border: '1px solid #1e293b', borderRadius: 6, fontSize: 12 }}
                  labelStyle={{ color: CHART_INK.text }}
                  itemStyle={{ color: CHART_INK.text }}
                  labelFormatter={(v) => formatFull(Number(v))}
                  formatter={(value, name) => [Number(value).toFixed(1), partLabel(String(name))]}
                  itemSorter={(item) => -Number(item.value)}
                />
                {riskParts.length > 1 && (
                  <Legend formatter={(v) => <span style={{ color: CHART_INK.text, fontSize: 12 }}>{partLabel(String(v))}</span>} />
                )}
                {riskParts.map((pid) => (
                  <Line
                    key={pid}
                    dataKey={pid}
                    stroke={partColor(pid)}
                    strokeWidth={2}
                    dot={false}
                    activeDot={{ r: 4, strokeWidth: 2, stroke: '#070b14' }}
                    connectNulls
                    isAnimationActive={false}
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        )}
      </Panel>

      <Panel
        title={channel ? `Sensor trend — ${channel}` : 'Sensor trend'}
        subtitle="Line = mean per bucket, shaded band = min–max"
        action={
          <select aria-label="Channel" value={channel} onChange={(e) => setChannel(e.target.value)} className={selectClass}>
            {visibleChannels.map((c) => (
              <option key={`${c.part_id}/${c.channel}`} value={c.channel}>
                {c.channel} ({partLabel(c.part_id)})
              </option>
            ))}
          </select>
        }
      >
        {telemetryRows.length === 0 ? (
          <EmptyChart message={telemetry.isLoading ? 'Loading…' : 'No telemetry for this channel in the selected range.'} />
        ) : (
          <div className="h-56" data-testid="telemetry-chart">
            <ResponsiveContainer width="100%" height="100%">
              <ComposedChart data={telemetryRows} margin={{ top: 8, right: 24, bottom: 4, left: 0 }}>
                <CartesianGrid stroke={CHART_INK.grid} vertical={false} />
                <XAxis
                  dataKey="t"
                  type="number"
                  scale="time"
                  domain={telemetry.data ? [telemetry.data.from * 1000, telemetry.data.to * 1000] : ['dataMin', 'dataMax']}
                  minTickGap={48}
                  ticks={rangeTicks(telemetry.data)}
                  tickFormatter={(v) => formatTick(v, minutes)}
                  stroke={CHART_INK.axis}
                  tick={{ fontSize: 11, fill: CHART_INK.muted }}
                />
                <YAxis domain={['auto', 'auto']} stroke={CHART_INK.axis} tick={{ fontSize: 11, fill: CHART_INK.muted }} width={56} />
                <Tooltip
                  cursor={{ stroke: CHART_INK.muted, strokeWidth: 1 }}
                  contentStyle={{ background: '#0b1220', border: '1px solid #1e293b', borderRadius: 6, fontSize: 12 }}
                  labelStyle={{ color: CHART_INK.text }}
                  itemStyle={{ color: CHART_INK.text }}
                  labelFormatter={(v) => formatFull(Number(v))}
                  formatter={(value, name) =>
                    name === 'band' && Array.isArray(value)
                      ? [`${Number(value[0]).toFixed(3)} – ${Number(value[1]).toFixed(3)}`, 'min – max']
                      : [Number(value).toFixed(3), 'mean']
                  }
                />
                <Area dataKey="band" stroke="none" fill="#338ced" fillOpacity={0.18} isAnimationActive={false} />
                <Line dataKey="mean" stroke="#338ced" strokeWidth={2} dot={false} isAnimationActive={false} />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
        )}
      </Panel>

      <Panel
        title="Alerts"
        subtitle={`${alertTotal} NAMUR O/F episode${alertTotal === 1 ? '' : 's'} in range · top deviating feature is a Z-score, not a fault-type diagnosis`}
        action={
          <div role="group" aria-label="Alert state filter" className="flex gap-1.5">
            <button
              type="button"
              onClick={() => {
                const q = new URLSearchParams({ machine_id: machineId, since: String(since) })
                if (partId) q.set('part_id', partId)
                if (states.length) q.set('state', states.join(','))
                exportCsv(`/api/alerts/export.csv?${q}`, 'forge-alerts.csv')
              }}
              className="rounded border border-slate-700 px-2 py-1 text-xs text-slate-300 hover:border-sky-400"
            >
              Export CSV
            </button>
            {(['O', 'F'] as const).map((code) => (
              <button
                key={code}
                type="button"
                aria-pressed={states.includes(code)}
                onClick={() => toggleState(code)}
                className={`rounded border px-2 py-1 text-xs ${states.includes(code) ? 'border-sky-400 bg-sky-500/15 text-sky-200' : 'border-slate-700 text-slate-400 hover:text-slate-200'}`}
              >
                Only {code}
              </button>
            ))}
          </div>
        }
      >
        {alerts.isError ? (
          <p className="text-sm text-red-400">Failed to load alerts.</p>
        ) : alertRows.length === 0 ? (
          <p className="rounded border border-slate-800 bg-slate-950/40 p-6 text-center text-sm text-slate-400">
            {alerts.isLoading ? 'Loading…' : 'No alerts in this range.'}
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs" data-testid="alerts-table">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="px-3 py-2 font-medium">Time</th>
                  <th className="px-3 py-2 font-medium">Machine / Part</th>
                  <th className="px-3 py-2 font-medium">NAMUR</th>
                  <th className="px-3 py-2 font-medium">Status</th>
                  <th className="px-3 py-2 text-right font-medium">Risk</th>
                  <th className="px-3 py-2 font-medium">Top deviating feature</th>
                  <th className="px-3 py-2 font-medium">Explanation</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70 text-slate-200">
                {alertRows.map((a) => (
                  <tr key={a.id} className="hover:bg-slate-800/30">
                    <td className="whitespace-nowrap px-3 py-2 font-mono text-slate-400">{formatFull(a.ts * 1000)}</td>
                    <td className="px-3 py-2 font-mono">
                      <Link to={`/machines/${encodeURIComponent(a.machine_id)}`} className="text-sky-300 hover:underline">
                        {a.machine_id}
                      </Link>{' '}
                      / {a.part_id}
                    </td>
                    <td className="px-3 py-2"><NamurBadge code={a.namur_state} /></td>
                    <td className="px-3 py-2 capitalize text-slate-300">{a.status ?? 'open'}{(a.occurrences ?? 1) > 1 ? ` · ${a.occurrences}×` : ''}</td>
                    <td className="px-3 py-2 text-right font-mono">{a.risk_score.toFixed(1)}</td>
                    <td className="px-3 py-2 font-mono text-slate-300">{a.top_sensor ?? '—'}</td>
                    <td className="px-3 py-2 text-slate-300">{a.explanation ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {alerts.hasNextPage && (
              <div className="flex justify-center pt-3">
                <button
                  type="button"
                  onClick={() => void alerts.fetchNextPage()}
                  disabled={alerts.isFetchingNextPage}
                  className="rounded border border-slate-700 px-3 py-1.5 text-xs text-slate-200 hover:border-sky-400"
                >
                  {alerts.isFetchingNextPage ? 'Loading…' : `Load more (${alertRows.length} of ${alertTotal})`}
                </button>
              </div>
            )}
          </div>
        )}
      </Panel>
    </div>
  )
}
