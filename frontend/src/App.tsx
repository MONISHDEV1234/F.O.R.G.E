import { BrowserRouter, NavLink, Navigate, Route, Routes } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { FleetPage } from './pages/FleetPage'
import { HistoryPage } from './pages/HistoryPage'
import { MachineTwinPage } from './pages/MachineTwinPage'
import { useForgeStore } from './store/useForgeStore'

function HealthBanner() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['health'],
    queryFn: () => fetch('/api/../health').then((r) => r.json()),
    refetchInterval: 10_000,
  })

  if (isLoading) return <div className="text-xs text-slate-400">Connecting…</div>
  if (isError || data?.status !== 'ok')
    return <div className="text-xs text-red-400">⚠ Backend unreachable</div>
  return (
    <div className="text-xs text-emerald-400">
      ✓ v{data.version} · DB {data.db_ok ? 'ok' : '⚠'}
    </div>
  )
}

export default function App() {
  const selectedMachineId = useForgeStore((s) => s.selectedMachineId)

  const linkClass = ({ isActive }: { isActive: boolean }) =>
    `rounded px-2.5 py-1 text-xs font-medium transition ${
      isActive ? 'bg-cyan-500/15 text-cyan-300' : 'text-slate-400 hover:text-slate-200'
    }`

  return (
    <BrowserRouter>
      <div className="min-h-dvh flex flex-col bg-slate-950 text-slate-100">
        <header className="border-b border-slate-800 bg-slate-950/90 px-6 py-3 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-6">
            <span className="font-bold tracking-widest text-cyan-400 text-lg">F.O.R.G.E.</span>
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
