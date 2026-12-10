import { BrowserRouter, Link, NavLink, Navigate, Route, Routes, useLocation, useMatch, useNavigate } from 'react-router-dom'
import { lazy, Suspense, useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { apiUrl, fetchAlertSummary, fetchAuthConfig, fetchHealth, fetchMachine, modelLabel } from './api/client'
import { MachineSelectPage } from './pages/MachineSelectPage'
import { FleetPage } from './pages/FleetPage'
import { SplashScreen } from './components/SplashScreen'
import { LoginPage } from './pages/LoginPage'
import { useAuthStore } from './store/useAuthStore'
import { useForgeStore } from './store/useForgeStore'

// Three.js and recharts are large; load them only when a page that needs them opens.
const MachineTwinPage = lazy(() => import('./pages/MachineTwinPage').then((m) => ({ default: m.MachineTwinPage })))
const HistoryPage = lazy(() => import('./pages/HistoryPage').then((m) => ({ default: m.HistoryPage })))
const AlertsPage = lazy(() => import('./pages/AlertsPage').then((m) => ({ default: m.AlertsPage })))
const MaintenancePage = lazy(() => import('./pages/MaintenancePage').then((m) => ({ default: m.MaintenancePage })))

/** Count of unresolved alert episodes for the nav badge. */
function AlertsBadge() {
  const offlineSimMode = useForgeStore((s) => s.offlineSimMode)
  const { data } = useQuery({ queryKey: ['alert-summary'], queryFn: fetchAlertSummary, refetchInterval: 5_000, enabled: !offlineSimMode })
  if (!data?.open) return null
  return (
    <span data-testid="alerts-badge" aria-label={`${data.open} open alerts`} className="ml-1.5 rounded-full bg-orange-500/90 px-1.5 py-px font-mono text-[10px] font-bold text-slate-950">
      {data.open > 99 ? '99+' : data.open}
    </span>
  )
}

function PageFallback() {
  return <div className="text-sm text-slate-400">Loading…</div>
}

function UserMenu() {
  const username = useAuthStore((s) => s.username)
  const role = useAuthStore((s) => s.role)
  const authRequired = useAuthStore((s) => s.authRequired)
  const logout = useAuthStore((s) => s.logout)
  if (!authRequired || !username) return null
  return (
    <div data-testid="user-menu" className="flex items-center gap-2 text-xs text-slate-300">
      <span className="font-mono">{username}</span>
      <span className="rounded border border-sky-800/70 bg-sky-500/10 px-1.5 py-0.5 text-[10px] uppercase tracking-wider text-sky-300">
        {role}
      </span>
      <button
        type="button"
        onClick={logout}
        className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:border-red-400 hover:text-red-200"
      >
        Sign out
      </button>
    </div>
  )
}

/** Ask the backend whether login is required and keep the answer in the auth store. */
function useAuthGate(): { ready: boolean; mustLogin: boolean } {
  const offlineSimMode = useForgeStore((s) => s.offlineSimMode)
  const token = useAuthStore((s) => s.token)
  const setAuthRequired = useAuthStore((s) => s.setAuthRequired)
  const { data, isError } = useQuery({
    queryKey: ['auth-config'],
    queryFn: fetchAuthConfig,
    enabled: !offlineSimMode,
    retry: 1,
    staleTime: 60_000,
  })
  useEffect(() => {
    if (data) setAuthRequired(data.auth_required)
  }, [data, setAuthRequired])
  if (offlineSimMode) return { ready: true, mustLogin: false }
  // If the backend is unreachable, render the app so the health banner can say so.
  if (isError) return { ready: true, mustLogin: false }
  if (!data) return { ready: false, mustLogin: false }
  return { ready: true, mustLogin: data.auth_required && !token }
}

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

/** Shows which machine is running and lets the user go back to the machine chooser. */
function ChangeMachine() {
  const onMachine = useMatch('/machines/:id')
  const id = onMachine?.params.id
  const { data } = useQuery({
    queryKey: ['machine', id],
    queryFn: () => fetchMachine(id as string),
    enabled: !!id,
    staleTime: 10_000,
  })
  if (!id) return null
  return (
    <div data-testid="current-machine" className="flex items-center gap-2 border-l border-slate-700 pl-4 text-xs">
      <span className="text-slate-400">
        Machine: <span className="font-semibold text-slate-100">{data ? modelLabel(data.machine_type) : id}</span>
      </span>
      <Link
        to="/choose"
        data-testid="change-machine"
        className="rounded border border-slate-500/60 bg-white/10 px-2.5 py-1 font-semibold text-slate-100 hover:bg-white/20"
      >
        ⇄ Change machine
      </Link>
    </div>
  )
}

/** Every fresh page load starts on the machine chooser, right after the intro. */
let landed = false
function LandOnChooser() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  useEffect(() => {
    if (landed) return
    landed = true
    if (pathname === '/' || pathname === '/fleet' || pathname.startsWith('/machines/')) {
      navigate('/choose', { replace: true })
    }
  }, [navigate, pathname])
  return null
}

export default function App() {
  const selectedMachineId = useForgeStore((s) => s.selectedMachineId)
  const offlineSimMode = useForgeStore((s) => s.offlineSimMode)
  const { ready, mustLogin } = useAuthGate()

  const linkClass = ({ isActive }: { isActive: boolean }) =>
    `rounded border px-2.5 py-1 text-xs font-semibold tracking-wide transition ${
      isActive
        ? 'border-sky-500/60 bg-sky-500/15 text-sky-300 shadow-[0_0_10px_rgba(56,189,248,0.2)]'
        : 'border-transparent text-slate-400 hover:border-sky-900/60 hover:text-sky-200'
    }`

  return (
    <BrowserRouter>
      <div className="relative min-h-dvh flex flex-col text-slate-100">
        <SplashScreen />
        {offlineSimMode && (
          <div
            data-testid="offline-sim-banner"
            className="w-full bg-amber-500/20 border-b border-amber-400/70 px-6 py-2 text-center text-xs font-bold uppercase tracking-widest text-amber-200"
          >
            SIMULATED PLAYBACK — scripted scenario, not live model output
          </div>
        )}

        <header className="border-b border-slate-800 bg-[#080808]/95 px-4 py-2 flex flex-wrap items-center justify-between gap-3">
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
              <NavLink to="/alerts" className={linkClass}>
                Alerts
                {!mustLogin && <AlertsBadge />}
              </NavLink>
              <NavLink to="/maintenance" className={linkClass}>
                Maintenance
              </NavLink>
              <NavLink to="/history" className={linkClass}>
                History
              </NavLink>
            </nav>
            <ChangeMachine />
            <LandOnChooser />
          </div>
          <div className="flex flex-wrap items-center gap-4">
            <HealthBanner />
            <UserMenu />
          </div>
        </header>

        <main className="flex-1 px-4 py-2.5">
          {!ready ? (
            <div className="text-sm text-slate-400">Connecting…</div>
          ) : mustLogin ? (
            <LoginPage />
          ) : (
          <Suspense fallback={<PageFallback />}>
          <Routes>
            <Route path="/" element={<Navigate to="/choose" replace />} />
            <Route path="/choose" element={<MachineSelectPage />} />
            <Route path="/fleet" element={<FleetPage />} />
            <Route path="/machines/:id" element={<MachineTwinPage />} />
            <Route path="/history" element={<HistoryPage />} />
            <Route path="/alerts" element={<AlertsPage />} />
            <Route path="/maintenance" element={<MaintenancePage />} />
            <Route path="*" element={<Navigate to="/fleet" replace />} />
          </Routes>
          </Suspense>
          )}
        </main>
      </div>
    </BrowserRouter>
  )
}
