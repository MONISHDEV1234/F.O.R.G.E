import { BrowserRouter, NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { apiUrl, fetchHealth } from './api/client'
import { FleetPage } from './pages/FleetPage'
import { HistoryPage } from './pages/HistoryPage'
import { MachineTwinPage } from './pages/MachineTwinPage'
import { useForgeStore } from './store/useForgeStore'

function HealthBanner() {
  const offlineSimMode = useForgeStore((s) => s.offlineSimMode)
  const targetUrl =
    typeof window !== 'undefined' ? `${window.location.origin}${apiUrl('/api/health')}` : apiUrl('/api/health')
  const { data, isLoading, isError, error, refetch, isFetching } = useQuery({
    queryKey: ['health'],
    queryFn: fetchHealth,
    refetchInterval: 10_000,
    retry: 1,
    enabled: !offlineSimMode,
  })

  if (offlineSimMode) {
    return (
      <div data-testid="health-banner" className="text-xs text-amber-300 font-mono">
        Offline-sim mode (no backend)
      </div>
    )
  }

  if (isLoading) {
    return (
      <div data-testid="health-banner" className="text-xs text-slate-400">
        Connecting to {targetUrl}…
      </div>
    )
  }
  if (isError || data?.status !== 'ok') {
    const msg = error instanceof Error ? error.message : 'Backend unreachable'
    return (
      <div data-testid="health-banner" className="flex items-center gap-2 text-xs text-red-400">
        <span>
          ⚠ Backend unreachable ({targetUrl}: {msg})
        </span>
        <button
          type="button"
          onClick={() => void refetch()}
          disabled={isFetching}
          className="rounded border border-red-500/40 bg-red-500/10 px-2 py-0.5 text-[11px] font-medium text-red-200 hover:bg-red-500/20"
        >
          {isFetching ? 'Retrying…' : 'Retry'}
        </button>
      </div>
    )
  }
  return (
    <div data-testid="health-banner" className="text-xs text-emerald-400">
      ✓ Connected ({targetUrl}) · v{data.version} · DB {data.db_ok ? 'ok' : '⚠'}
    </div>
  )
}

export default function App() {
  const selectedMachineId = useForgeStore((s) => s.selectedMachineId)
  const offlineSimMode = useForgeStore((s) => s.offlineSimMode)

  const linkClass = ({ isActive }: { isActive: boolean }) =>
    `border px-2.5 py-1 text-xs font-bold uppercase tracking-wider transition ${
      isActive
        ? 'border-red-500/80 bg-red-500/20 text-amber-300 shadow-[0_0_10px_rgba(239,68,68,0.25)]'
        : 'border-transparent text-slate-400 hover:border-red-900/60 hover:text-amber-200'
    }`

  return (
    <BrowserRouter>
      <div className="relative min-h-dvh flex flex-col bg-[#050507] text-slate-100">
        <div className="uk-scanlines pointer-events-none fixed inset-0 z-50 opacity-50" />
        {offlineSimMode && (
          <div
            data-testid="offline-sim-banner"
            className="w-full bg-amber-500/20 border-b border-amber-400/70 px-6 py-2 text-center text-xs font-bold uppercase tracking-widest text-amber-200"
          >
            SIMULATED PLAYBACK — scripted scenario, not live model output
          </div>
        )}

        <header className="border-b border-red-900/60 bg-[#080507]/95 px-6 py-3 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-6">
            <span className="uk-glow-red font-black tracking-[0.22em] text-red-500 text-lg">
              F.O.R.G.E.<span className="text-amber-400 text-xs ml-1.5">// TERMINAL</span>
            </span>
            <nav className="flex items-center gap-1">
              <NavLink to="/fleet" className={linkClass}>
                Fleet
              </NavLink>
              <NavLink to={`/machines/${encodeURIComponent(selectedMachineId)}`} className={linkClass}>
                3D Twin
              </NavLink>
              <NavLink to="/history" className={linkClass}>
                History
              </NavLink>
            </nav>
          </div>
          <HealthBanner />
        </header>

        <main className="flex-1 p-6">
          <Routes>
            <Route path="/" element={<Navigate to="/fleet" replace />} />
            <Route path="/fleet" element={<FleetPage />} />
            <Route path="/machines/:id" element={<MachineTwinPage />} />
            <Route path="/history" element={<HistoryPage />} />
            <Route path="*" element={<Navigate to="/fleet" replace />} />
          </Routes>
        </main>
      </div>
    </BrowserRouter>
  )
}
