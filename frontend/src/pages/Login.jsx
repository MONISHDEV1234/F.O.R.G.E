// pages/Login.jsx — F.O.R.G.E Authentication Portal
import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { authAPI } from '../services/api'
import useAuthStore from '../state/authStore'
import { Activity } from 'lucide-react'

const ROLE_ROUTES = {
  admin:    '/admin',
  engineer: '/engineer',
  operator: '/operator',
}

export default function Login() {
  const navigate = useNavigate()
  const { login, token, user } = useAuthStore()
  const [form, setForm]       = useState({ username: '', password: '' })
  const [error, setError]     = useState('')
  const [loading, setLoading] = useState(false)

  // Redirect if already logged in
  useEffect(() => {
    if (token && user) {
      navigate(ROLE_ROUTES[user.role] || '/engineer', { replace: true })
    }
  }, [token, user, navigate])

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!form.username || !form.password) {
      setError('Please enter username and password.')
      return
    }
    setLoading(true)
    setError('')
    try {
      const res = await authAPI.login(form.username, form.password)
      login(res.data.token, res.data.user)
      navigate(ROLE_ROUTES[res.data.user.role] || '/engineer', { replace: true })
    } catch (e) {
      setError(e.response?.data?.error || 'Authentication failed. Check credentials.')
    } finally {
      setLoading(false)
    }
  }

  const quickLogin = (username, password) => {
    setForm({ username, password })
  }

  return (
    <div className="min-h-screen w-screen flex items-center justify-center bg-gradient-to-br from-[#0a0b16] via-[#101226] to-[#06070c] p-6 font-sans relative overflow-hidden">
      
      {/* Subtle background glow */}
      <div className="absolute w-[500px] h-[500px] bg-[rgba(30,91,240,0.05)] rounded-full blur-[120px] pointer-events-none z-0" />

      {/* Main Login Card */}
      <div className="w-full max-w-[400px] glass rounded-[32px] p-8 md:p-10 shadow-[0_25px_50px_-12px_rgba(0,0,0,0.6)] flex flex-col items-center relative z-10 select-none">
        
        {/* Logo Icon */}
        <div className="w-16 h-16 rounded-full bg-[#1b55e2] flex items-center justify-center mb-6 shadow-[0_0_24px_rgba(27,85,226,0.6)] border border-[#3b75ff]/20">
          <Activity className="w-8 h-8 text-white animate-pulse" />
        </div>

        {/* Branding Title */}
        <h1 className="text-3xl font-extrabold tracking-wide text-white mb-1.5 font-sans">
          F.O.R.G.E
        </h1>
        <p className="text-[13px] text-slate-300 tracking-wide font-medium mb-8 text-center uppercase font-sans">
          Predictive Maintenance Engine
        </p>

        {/* Form */}
        <form onSubmit={handleSubmit} className="w-full flex flex-col gap-4">
          
          {/* Username Input */}
          <div className="w-full">
            <input
              id="username-input"
              type="text"
              autoComplete="username"
              placeholder="Username / ID"
              value={form.username}
              onChange={(e) => setForm((f) => ({ ...f, username: e.target.value }))}
              className="w-full px-5 py-4 rounded-2xl bg-[#15172c] border border-[#252846] text-white placeholder-[#505777] text-sm focus:outline-none focus:border-[#1b55e2] focus:ring-1 focus:ring-[#1b55e2] transition-all duration-200 font-sans"
            />
          </div>

          {/* Password Input */}
          <div className="w-full">
            <input
              id="password-input"
              type="password"
              autoComplete="current-password"
              placeholder="Password"
              value={form.password}
              onChange={(e) => setForm((f) => ({ ...f, password: e.target.value }))}
              className="w-full px-5 py-4 rounded-2xl bg-[#15172c] border border-[#252846] text-white placeholder-[#505777] text-sm focus:outline-none focus:border-[#1b55e2] focus:ring-1 focus:ring-[#1b55e2] transition-all duration-200 font-sans"
            />
          </div>

          {error && (
            <div className="text-xs text-red-400 bg-red-950/20 border border-red-900/30 px-4 py-3 rounded-xl w-full text-center animate-fade-up">
              {error}
            </div>
          )}

          {/* Submit Button */}
          <button
            id="login-submit-btn"
            type="submit"
            disabled={loading}
            className="w-full py-4 rounded-2xl bg-[#1b55e2] hover:bg-[#2563eb] active:scale-[0.99] text-white font-semibold text-sm transition-all duration-150 shadow-[0_6px_24px_rgba(27,85,226,0.4)] cursor-pointer mt-2 disabled:opacity-50"
          >
            <span className="flex items-center justify-center gap-2">
              {loading ? 'VERIFYING...' : 'Access Command Center'}
            </span>
          </button>
        </form>

        {/* Quick-fill demo credentials */}
        <div className="mt-8 w-full border-t border-[#1e223b]/80 pt-6 flex flex-col items-center">
          <p className="text-[11px] text-slate-300 tracking-wide font-mono font-bold uppercase mb-3">BYPASS CREDENTIALS (DEMO)</p>
          <div className="grid grid-cols-3 gap-2 w-full">
            {[
              { label: 'ENGINEER', u: 'engineer', p: 'engineer123' },
              { label: 'OPERATOR', u: 'operator', p: 'operator123' },
              { label: 'ADMIN',    u: 'admin',    p: 'admin123'    },
            ].map(({ label, u, p }) => (
              <button
                key={u}
                id={`quick-login-${u}`}
                type="button"
                onClick={() => quickLogin(u, p)}
                className="ripple py-2 text-[11px] rounded-xl font-bold tracking-wide font-mono bg-[#15172c] border border-[#252846] text-slate-300 hover:text-white hover:border-[#1b55e2]/50 hover:bg-[#1b55e2]/10 transition-all duration-200 cursor-pointer text-center"
              >
                {label}
              </button>
            ))}
          </div>
        </div>

        {/* Footer */}
        <div className="text-slate-300 text-[11px] font-mono tracking-wide mt-6 text-center">
          F.O.R.G.E. Platform v1.0.0 • Secured via Local Auth
        </div>

      </div>
    </div>
  )
}
