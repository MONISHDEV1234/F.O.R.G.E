import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'

function HealthBanner() {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['health'],
    queryFn: () => fetch('/api/../health').then(r => r.json()),
    refetchInterval: 10_000,
  })

  if (isLoading) return <div className="text-sm text-slate-400">Connecting to backend…</div>
  if (isError || data?.status !== 'ok')
    return <div className="text-sm text-red-400">⚠ Backend unreachable</div>
  return (
    <div className="text-sm text-green-400">
      ✓ Backend v{data.version} · Python {data.python} · DB {data.db_ok ? 'ok' : '⚠'}
    </div>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <div className="min-h-dvh flex flex-col">
        {/* Minimal nav – will be replaced in Phase 4 */}
        <header className="border-b border-[var(--forge-border)] px-6 py-3 flex items-center justify-between">
          <span className="font-bold tracking-widest text-[var(--forge-accent)] text-lg">
            F.O.R.G.E.
          </span>
          <HealthBanner />
        </header>

        <main className="flex-1 flex items-center justify-center p-8">
          <Routes>
            <Route path="/" element={<Navigate to="/fleet" replace />} />
            <Route path="/fleet" element={<PlaceholderPage name="Fleet" />} />
            <Route path="/machines/:id" element={<PlaceholderPage name="Machine Twin" />} />
            <Route path="/history" element={<PlaceholderPage name="History" />} />
            <Route path="/maintenance" element={<PlaceholderPage name="Maintenance" />} />
            <Route path="/admin" element={<PlaceholderPage name="Admin" />} />
            <Route path="/login" element={<PlaceholderPage name="Login" />} />
          </Routes>
        </main>
      </div>
    </BrowserRouter>
  )
}

function PlaceholderPage({ name }: { name: string }) {
  return (
    <div className="text-center">
      <h1 className="text-3xl font-bold text-slate-200 mb-2">{name}</h1>
      <p className="text-slate-500">Phase 0 scaffold — full UI coming in Phase 4.</p>
    </div>
  )
}
