// components/Header.jsx — F.O.R.G.E App Header
import { useState, useEffect, useRef } from 'react'
import { useNavigate, useLocation } from 'react-router-dom'
import useTelemetryStore from '../state/telemetryStore'
import useAlertStore from '../state/alertStore'
import useAuthStore from '../state/authStore'
import { Activity, Bell, CheckCircle } from 'lucide-react'
import { machinesAPI } from '../services/api'

export default function Header() {
  const navigate = useNavigate()
  const location = useLocation()
  const connectionStatus = useTelemetryStore((s) => s.connectionStatus)
  const unreadCount = useAlertStore((s) => s.unreadCount)
  const { user, logout } = useAuthStore()

  // Popup toggle and active states
  const [allowPopups, setAllowPopups] = useState(() => {
    return localStorage.getItem('forge_critical_popups') !== 'false'
  })
  const [activePopupAlert, setActivePopupAlert] = useState(null)
  const [repairState, setRepairState] = useState('idle')
  const lastPoppedAlertIdRef = useRef(null)

  const alerts = useAlertStore((s) => s.alerts)

  useEffect(() => {
    localStorage.setItem('forge_critical_popups', allowPopups ? 'true' : 'false')
  }, [allowPopups])

  // Watch for incoming critical alerts
  useEffect(() => {
    if (!allowPopups || alerts.length === 0) {
      setActivePopupAlert(null)
      return
    }

    // Find the newest critical alarm (Risk Score >= 85%)
    const newestCritical = alerts.find(a => a.severity === 'critical')
    if (newestCritical) {
      const alertUniqueId = newestCritical.id || newestCritical._localId
      if (lastPoppedAlertIdRef.current !== alertUniqueId) {
        lastPoppedAlertIdRef.current = alertUniqueId
        setActivePopupAlert(newestCritical)
        setRepairState('idle')
      }
    } else {
      setActivePopupAlert(null)
    }
  }, [alerts, allowPopups])

  const handleResolve = async () => {
    if (!activePopupAlert) return
    setRepairState('busy')
    try {
      const diag = activePopupAlert.diagnosis_json ? (
        typeof activePopupAlert.diagnosis_json === 'string'
          ? JSON.parse(activePopupAlert.diagnosis_json)
          : activePopupAlert.diagnosis_json
      ) : null

      const isFacility = activePopupAlert.machine_id === 'facility_wide'
      if (isFacility && diag?.machines_affected) {
        await Promise.all(diag.machines_affected.map(mid => machinesAPI.clearFault(mid)))
        diag.machines_affected.forEach(mid => {
          useTelemetryStore.getState().clearFaultSuccess(mid)
        })
      } else {
        await machinesAPI.clearFault(activePopupAlert.machine_id)
        useTelemetryStore.getState().clearFaultSuccess(activePopupAlert.machine_id)
      }
      setRepairState('success')
      setTimeout(() => {
        setActivePopupAlert(null)
      }, 1000)
    } catch (err) {
      console.error("Auto-repair failed:", err)
      setRepairState('idle')
    }
  }

  const handleDismiss = () => {
    setActivePopupAlert(null)
  }

  // Count active live connections
  const connectedCount = Object.values(connectionStatus).filter((s) => s === 'connected').length
  
  // Detect active path
  const currentPath = location.pathname
  const isComponents = currentPath.includes('/components') && !currentPath.includes('/components/')
  const isEngineer = currentPath.includes('/engineer') || (currentPath.includes('/components/') && user?.role === 'engineer')
  const isOperator = currentPath.includes('/operator') || (currentPath.includes('/components/') && user?.role === 'operator')
  const isAdmin = currentPath.includes('/admin')

  const diag = activePopupAlert?.diagnosis_json ? (
    typeof activePopupAlert.diagnosis_json === 'string'
      ? JSON.parse(activePopupAlert.diagnosis_json)
      : activePopupAlert.diagnosis_json
  ) : null

  return (
    <>
      <header className="sticky top-0 z-50 w-full px-6 py-4 flex items-center justify-between border-b border-[#1e223b]/80 bg-[#0a0b16] select-none font-sans">
        {/* Left side: Brand Logo */}
        <div 
          onClick={() => navigate('/')} 
          className="flex items-center gap-3 cursor-pointer group"
        >
          <div
            className="w-8 h-8 rounded-lg flex items-center justify-center transition-all duration-300 shadow-[0_0_15px_rgba(27,85,226,0.4)]"
            style={{ background: 'linear-gradient(135deg, #3870e0 0%, #1e4eb8 100%)' }}
          >
            <Activity className="w-4.5 h-4.5 text-white animate-pulse" />
          </div>
          <div>
            <h1 className="text-sm font-extrabold tracking-wide text-white">
              F.O.R.G.E
            </h1>
            <span className="text-[11px] font-semibold text-slate-300 tracking-wide uppercase block mt-0.5">
              Predictive Diagnostics
            </span>
          </div>
        </div>

        {/* Center Nav Link Tabs - Hidden for clean header layout */}
        <nav className="hidden md:flex items-center gap-1.5" />

        {/* Right side: Profile Pill, Active indicator, Bell notification, and Logout button */}
        <div className="flex items-center gap-3 md:gap-4">
          
          {/* Critical Alarm Popup Toggle Switch */}
          <button
            onClick={() => setAllowPopups(!allowPopups)}
            title={allowPopups ? "Mute critical popup alerts" : "Enable critical popup alerts"}
            className={`py-1.5 rounded-xl border text-[11px] font-mono font-bold tracking-normal cursor-pointer transition-all duration-150 ${
              allowPopups
                ? 'bg-red-500/10 border-red-500/30 text-red-400 shadow-[0_0_12px_rgba(238,103,92,0.1)]'
                : 'bg-[#15172c] border-[#252846] text-slate-300'
            }`}
            style={{ paddingLeft: '16px', paddingRight: '16px' }}
          >
            {allowPopups ? 'CRITICAL POPUPS: ON' : 'CRITICAL POPUPS: MUTED'}
          </button>

          {/* Stream Status check */}
          <div className="flex items-center justify-center w-8 h-8 rounded-full bg-[#15172c] border border-[#252846] text-emerald-400" title={`${connectedCount} stream(s) connected`}>
            <CheckCircle className="w-4 h-4" />
          </div>

          {/* Bell Notification */}
          <div className="relative flex items-center justify-center w-8 h-8 rounded-full bg-[#15172c] border border-[#252846] text-slate-300 hover:text-white cursor-pointer" onClick={() => navigate('/engineer')}>
            <Bell className="w-4 h-4" />
            {unreadCount > 0 && (
              <span className="absolute -top-1 -right-1 w-4 h-4 bg-red-500 text-white text-[11px] rounded-full flex items-center justify-center font-bold font-mono">
                {unreadCount}
              </span>
            )}
          </div>

          {/* Profile Pill */}
          <div className="flex items-center gap-2 px-3 py-1 bg-[#15172c] border border-[#252846] rounded-full select-none">
            <div className="w-6 h-6 rounded-full bg-[#1b55e2] text-white flex items-center justify-center text-[11px] font-bold uppercase">
              {(user?.username || 'U')[0]}
            </div>
            <span className="text-xs font-semibold text-slate-300 hidden sm:inline pr-1">
              {user?.username || 'user'}
            </span>
          </div>

          {/* Logout Button */}
          <button
            onClick={() => { logout(); navigate('/login') }}
            className="py-1.5 rounded-xl border border-white/10 text-xs font-semibold text-slate-300 hover:text-[#ee675c] bg-[#15172c] hover:bg-[#ee675c]/10 active:scale-95 transition-all cursor-pointer"
            style={{ paddingLeft: '18px', paddingRight: '18px' }}
          >
            Logout
          </button>

        </div>
      </header>

      {/* Critical Alarm Modal Popup Overlay */}
      {activePopupAlert && (
        <div 
          onClick={handleDismiss}
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/75 backdrop-blur-md p-4 animate-fade-up cursor-default"
        >
          <div 
            onClick={(e) => {
              e.stopPropagation()
              // Navigate to the affected machine's view on card click
              const mid = activePopupAlert.machine_id
              if (mid && mid !== 'facility_wide') {
                useTelemetryStore.getState().setActiveMachine(mid)
                if (user?.role === 'operator') {
                  if (location.pathname === '/operator') {
                    const el = document.getElementById(`operator-machine-${mid}`)
                    if (el) {
                      el.scrollIntoView({ behavior: 'smooth', block: 'center' })
                      el.classList.add('highlight-machine-panel')
                      setTimeout(() => el.classList.remove('highlight-machine-panel'), 2000)
                    }
                  } else {
                    navigate('/operator', { state: { scrollToMachine: mid } })
                  }
                } else if (user?.role === 'admin') {
                  navigate(`/components/${mid}`)
                } else {
                  navigate('/engineer')
                }
              } else if (mid === 'facility_wide') {
                if (user?.role === 'operator') {
                  navigate('/operator')
                } else if (user?.role === 'admin') {
                  navigate('/components')
                } else {
                  navigate('/engineer')
                }
              }
              setActivePopupAlert(null)
            }}
            className="w-full max-w-lg bg-[#0d0f20] border border-red-500/20 hover:border-red-500/40 rounded-[32px] p-6 shadow-[0_25px_50px_rgba(0,0,0,0.85)] hover:shadow-[0_25px_50px_rgba(238,103,92,0.1)] flex flex-col gap-5 relative overflow-hidden transition-all duration-200 cursor-pointer select-none"
          >
            {/* Click to inspect tip banner */}
            <div className="text-center text-[11px] font-mono font-bold text-red-400/80 bg-red-500/5 py-1.5 px-4 border-b border-red-500/10 -mx-6 -mt-6 mb-1 tracking-wide uppercase flex items-center justify-center gap-1.5">
              <span>🔗</span> Click card text or body to inspect system twin
            </div>

            {/* Header */}
            <div className="flex items-start gap-4">
              <div className="w-12 h-12 rounded-full bg-red-500/10 border border-red-500/30 flex items-center justify-center text-red-500 shrink-0 text-xl">
                ⚠️
              </div>
              <div className="flex-1 min-w-0">
                <span className="text-[11px] font-mono font-bold text-red-500 bg-red-500/10 px-2 py-0.5 rounded-md border border-red-500/20 uppercase tracking-wide">
                  {activePopupAlert.machine_id === 'facility_wide' ? 'FACILITY GRID CRITICAL ALARM' : 'CRITICAL MACHINE ALARM'}
                </span>
                <h2 className="text-xl font-extrabold text-white tracking-wide mt-2 font-sans">
                  System Spike: {activePopupAlert.machine_id === 'facility_wide' ? 'GLOBAL GRID' : activePopupAlert.machine_id}
                </h2>
                <p className="text-xs text-slate-300 mt-1 font-semibold font-sans">
                  ML Assessment Risk Score: <span className="text-red-400 font-bold font-mono">{Math.round(activePopupAlert.risk_score)}%</span>
                </p>
              </div>
            </div>

            {/* Content summary */}
            <div className="flex flex-col gap-1 bg-[#15172c] border border-[#252846] p-4 rounded-2xl">
              <span className="text-[11px] font-mono font-bold text-slate-300 uppercase tracking-wide">AI DIAGNOSTICS</span>
              <p className="text-sm font-semibold text-white leading-relaxed mt-1 font-sans">
                {diag?.summary || activePopupAlert.message}
              </p>
            </div>

            {/* Recommended action */}
            {diag?.recommended_action && (
              <div className="flex flex-col gap-1 bg-red-950/10 border border-red-500/20 p-4 rounded-2xl text-red-400">
                <span className="text-[11px] font-mono font-bold text-red-500 uppercase tracking-wide">RECOMMENDED MITIGATION ROUTINE</span>
                <p className="text-xs font-semibold leading-relaxed mt-1 font-sans">
                  {diag.recommended_action}
                </p>
              </div>
            )}

            {/* Affected Machines list for facility alerts */}
            {activePopupAlert.machine_id === 'facility_wide' && diag?.machines_affected && (
              <div className="text-[11px] font-mono text-slate-300 bg-black/20 p-3 rounded-xl border border-white/5">
                <span className="text-[#fdd663] font-bold">AFFECTED SYSTEMS:</span> {diag.machines_affected.join(', ')}
              </div>
            )}

            {/* Action buttons */}
            <div className="flex flex-col gap-3 mt-2">
              <button
                onClick={(e) => {
                  e.stopPropagation()
                  handleResolve()
                }}
                disabled={repairState === 'busy'}
                className={`w-full py-4 rounded-2xl text-white font-extrabold text-sm transition-all duration-150 cursor-pointer shadow-[0_4px_15px_rgba(16,185,129,0.25)] flex items-center justify-center gap-2 ${
                  repairState === 'busy'
                    ? 'bg-yellow-500/80 font-bold'
                    : repairState === 'success'
                    ? 'bg-emerald-500'
                    : 'bg-emerald-600 hover:bg-emerald-500 active:scale-[0.99]'
                }`}
              >
                {repairState === 'busy' && '⚡ EXECUTE CORE RECOVERY...'}
                {repairState === 'success' && '✅ RECOVERY ROUTINE ENGAGED!'}
                {repairState === 'idle' && '🔧 Engaged Auto-Repair / Reset Core'}
              </button>

              <button
                onClick={(e) => {
                  e.stopPropagation()
                  handleDismiss()
                }}
                className="w-full py-3.5 rounded-2xl bg-[#15172c] border border-[#252846] text-slate-300 hover:text-white text-xs font-bold transition-all duration-150 hover:bg-[#1e223b] active:scale-[0.99] cursor-pointer"
              >
                Acknowledge Alert & Close
              </button>
            </div>

          </div>
        </div>
      )}
    </>
  )
}
