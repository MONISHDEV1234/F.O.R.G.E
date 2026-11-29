import { useQuery } from '@tanstack/react-query'
import { fetchAlerts } from '../api/client'
import { NamurBadge } from '../components/NamurBadge'

export function HistoryPage() {
  const { data: alerts = [], isLoading, isError } = useQuery({
    queryKey: ['alerts'],
    queryFn: () => fetchAlerts(100),
    refetchInterval: 5_000,
  })

  if (isLoading) return <div className="text-sm text-slate-400">Loading alert history…</div>
  if (isError) return <div className="text-sm text-red-400">Failed to load alert history.</div>

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-4">
      <div>
        <h1 className="text-2xl font-bold text-slate-100">Alert &amp; Anomaly History</h1>
        <p className="text-sm text-slate-400">
          Persisted NAMUR O/F episodes with Z-score top deviating feature (not a fault-type classifier).
        </p>
      </div>

      {alerts.length === 0 ? (
        <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-400">
          No alerts recorded yet.
        </div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-900/75">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-800 bg-slate-950/70 text-slate-400">
              <tr>
                <th className="px-3 py-2">Time</th>
                <th className="px-3 py-2">Machine / Part</th>
                <th className="px-3 py-2">NAMUR</th>
                <th className="px-3 py-2">Risk Index</th>
                <th className="px-3 py-2">Top Deviating Feature</th>
                <th className="px-3 py-2">Explanation</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70 text-slate-200">
              {alerts.map((a) => (
                <tr key={a.id} className="hover:bg-slate-800/30">
                  <td className="whitespace-nowrap px-3 py-2 font-mono text-slate-400">
                    {new Date(a.ts * 1000).toLocaleTimeString([], { hour12: false })}
                  </td>
                  <td className="px-3 py-2 font-mono">
                    {a.machine_id} / {a.part_id}
                  </td>
                  <td className="px-3 py-2">
                    <NamurBadge code={a.namur_state} />
                  </td>
                  <td className="px-3 py-2 font-mono">{a.risk_score.toFixed(1)}</td>
                  <td className="px-3 py-2 font-mono text-cyan-300">{a.top_sensor ?? '—'}</td>
                  <td className="px-3 py-2 text-slate-300">{a.explanation ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
