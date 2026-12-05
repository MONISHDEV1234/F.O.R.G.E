import { useState, type FormEvent } from 'react'
import { login } from '../api/client'
import { useAuthStore } from '../store/useAuthStore'

export function LoginPage() {
  const storeLogin = useAuthStore((s) => s.login)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const res = await login(username.trim(), password)
      storeLogin({ token: res.access_token, username: res.username ?? username.trim(), role: res.role })
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Login failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="flex min-h-[70dvh] items-center justify-center px-4">
      <form
        onSubmit={submit}
        data-testid="login-form"
        className="uk-panel flex w-full max-w-sm flex-col gap-4 p-6"
        aria-labelledby="login-title"
      >
        <div>
          <h1 id="login-title" className="text-lg font-bold tracking-wide text-sky-300">
            Sign in to F.O.R.G.E.
          </h1>
          <p className="mt-1 text-xs text-slate-400">
            This backend requires authentication. Ask an admin for an account
            (created with <code className="text-slate-300">python -m app.manage create-user</code>).
          </p>
        </div>

        <label className="flex flex-col gap-1 text-xs text-slate-300">
          Username
          <input
            autoFocus
            autoComplete="username"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
            className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-sky-400"
          />
        </label>

        <label className="flex flex-col gap-1 text-xs text-slate-300">
          Password
          <input
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            className="rounded border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-sky-400"
          />
        </label>

        {error && (
          <p role="alert" className="rounded border border-red-500/40 bg-red-500/10 px-3 py-2 text-xs text-red-300">
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={busy || !username || !password}
          className="rounded bg-sky-500 px-3 py-2 text-sm font-bold text-slate-950 hover:bg-sky-400"
        >
          {busy ? 'Signing in…' : 'Sign in'}
        </button>
      </form>
    </div>
  )
}
