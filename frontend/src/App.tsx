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
    `rounded border px-2.5 py-1 text-xs font-semibold tracking-wide transition ${
      isActive
        ? 'border-sky-500/60 bg-sky-500/15 text-sky-300 shadow-[0_0_10px_rgba(56,189,248,0.2)]'
        : 'border-transparent text-slate-400 hover:border-sky-900/60 hover:text-sky-200'
    }`

  return (
    <BrowserRouter>
      <div className="relative min-h-dvh flex flex-col bg-[#03050a] text-slate-100">
        {offlineSimMode && (
          <div
            data-testid="offline-sim-banner"
            className="w-full bg-amber-500/20 border-b border-amber-400/70 px-6 py-2 text-center text-xs font-bold uppercase tracking-widest text-amber-200"
          >
            SIMULATED PLAYBACK — scripted scenario, not live model output
          </div>
        )}

        <header className="border-b border-sky-950/80 bg-[#050811]/95 px-4 py-2 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-5">
            <span className="font-bold tracking-widest text-sky-400 text-base">
              F.O.R.G.E.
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

        <main className="flex-1 px-4 py-2.5">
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
