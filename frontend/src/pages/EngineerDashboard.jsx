// pages/EngineerDashboard.jsx — Primary Engineer View
// Identical layout to Admin Component Detail view (Image 1)

import { useState, useEffect, Suspense } from 'react'
import { useNavigate } from 'react-router-dom'
import useAuthStore from '../state/authStore'
import useTelemetryStore from '../state/telemetryStore'
import { useSSEStream } from '../hooks/useSSEStream'
import { machinesAPI } from '../services/api'
import { ArrowLeft } from 'lucide-react'

import Scene from '../canvas/Scene'
import MachineCard from '../components/MachineCard'
import RiskGauge from '../components/RiskGauge'
import AIAlertLog from '../components/AIAlertLog'
import MLAccuracyMatrix from '../components/MLAccuracyMatrix'
import ControlPanel from '../components/ControlPanel'
import TweakPanel from '../components/TweakPanel'
import TweekToast from '../components/TweekToast'
import Header from '../components/Header'
import TelemetryChart from '../components/TelemetryChart'

// ── Connection status indicator ──────────────────────────────────────────────
function StatusDot({ machineId }) {
  const status = useTelemetryStore((s) => s.connectionStatus[machineId] || 'disconnected')
  const configs = {
    connected:    { color: '#81c995', label: 'LIVE',         blink: true  },
    connecting:   { color: '#fdd663', label: 'CONNECTING..', blink: false },
    error:        { color: '#ee675c', label: 'CONN ERROR',   blink: true  },
    disconnected: { color: '#9aa0a6', label: 'OFFLINE',      blink: false },
  }
  const cfg = configs[status] || configs.disconnected
  return (
    <div className="flex items-center gap-2">
      <div
        className="w-1.5 h-1.5 rounded-full"
        style={{
          background: cfg.color,
          animation: cfg.blink ? 'blink 1.4s ease-in-out infinite' : 'none',
        }}
      />
      <span className="text-[11px] font-bold tracking-wide" style={{ color: cfg.color }}>
        {cfg.label}
      </span>
    </div>
  )
}

function SimulationView({ machine }) {
  const { dataRef } = useSSEStream(machine.machine_id)
  const riskScore   = useTelemetryStore((s) => s.riskScores[machine.machine_id] || 0)
  const lastCleared = useTelemetryStore((s) => s.lastClearedAt[machine.machine_id])
  const [historyData, setHistoryData] = useState([])
  const [showLogs, setShowLogs] = useState(false)
  const [showAccuracy, setShowAccuracy] = useState(false)

  // Immediately flush chart history and telemetry ref risk metrics on repair or machine transition
  useEffect(() => {
    setHistoryData([])
    if (dataRef.current) {
      dataRef.current.risk_score = 0.0
    }
  }, [lastCleared, machine.machine_id, dataRef])

  useEffect(() => {
    // 1 Hz Throttled Sampler to push data from dataRef to the Recharts history list
    const interval = setInterval(() => {
      const cur = dataRef.current
      if (!cur || cur.timestamp === null) return

      const formatTime = (ts) => {
        if (!ts) return ''
        const date = typeof ts === 'number' ? new Date(ts * 1000) : new Date(ts)
        return date.toLocaleTimeString('en-US', {
          hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit'
        })
      }

      const newSample = {
        timestamp: formatTime(cur.timestamp),
        rpm: Math.round(cur.rpm),
        temperature: Number(cur.temperature.toFixed(1)),
        vibration: Number(cur.vibration.toFixed(3)),
        current: Number(cur.current.toFixed(2)),
      }

      setHistoryData((prev) => {
        const updated = [...prev, newSample]
        if (updated.length > 30) {
          return updated.slice(updated.length - 30)
        }
        return updated
      })
    }, 1000)

    return () => clearInterval(interval)
  }, [dataRef])

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-3 animate-fade-up flex-1 min-h-0 h-full w-full">
      {/* Left Column: Component Info Card, Risk Assessment, and Control Desk */}
      <div className="lg:col-span-1 flex flex-col gap-3 overflow-y-auto min-h-0 pr-1">
        
        {/* Component Info Card */}
        <div className="bg-[#0d0f20]/90 border border-white/5 shadow-[0_20px_50px_rgba(0,0,0,0.4)] rounded-2xl p-4 flex flex-col items-center select-none text-center shrink-0">
          {/* Avatar Circle */}
          <div className="w-14 h-14 rounded-full bg-[#1b55e2] flex items-center justify-center text-2xl font-extrabold text-white mb-2 shadow-[0_0_24px_rgba(27,85,226,0.5)] border border-[#3b75ff]/20">
            ⚙️
          </div>
          {/* Component Name */}
          <h2 className="text-base font-extrabold text-white font-sans tracking-wide">
            {machine.name}
          </h2>
          {/* Component Type */}
          <p className="text-xs font-semibold text-slate-300 mt-1 uppercase tracking-wide font-mono">
            {machine.type.replace(/_/g, ' ').toUpperCase()}
          </p>

          {/* Quick Info */}
          <div className="w-full mt-3 pt-3 border-t border-white/5 flex flex-col gap-2 text-left">
            <div className="flex justify-between items-center text-xs">
              <span className="text-slate-300 font-semibold">Location</span>
              <span className="text-[#e8eaed] font-bold font-mono">{machine.location}</span>
            </div>
            <div className="flex justify-between items-center text-xs">
              <span className="text-slate-300 font-semibold">System ID</span>
              <span className="text-slate-300 font-mono font-bold bg-[#15172c] border border-white/5 px-2 py-0.5 rounded-md text-[11px]">{machine.machine_id}</span>
            </div>
          </div>
        </div>

        {/* Risk Assessment Gauge Card */}
        <div className="bg-[#0d0f20]/90 border border-white/5 shadow-[0_20px_50px_rgba(0,0,0,0.4)] rounded-2xl p-4 flex flex-col items-center shrink-0">
          <span className="text-[11px] font-bold tracking-wide text-slate-300 uppercase bg-[#15172c] px-3.5 py-1.5 rounded-full border border-white/5 mb-2">
            ML Risk Assessment
          </span>
          <RiskGauge score={riskScore} machineId={machine.machine_id} />
        </div>

        {/* Control Desk */}
        <div className="bg-[#0d0f20]/90 border border-white/5 shadow-[0_20px_50px_rgba(0,0,0,0.4)] rounded-2xl p-4 flex flex-col gap-3 shrink-0">
          <h3 className="text-xs font-bold text-white tracking-wide uppercase font-mono">Control Desk</h3>
          <ControlPanel machineId={machine.machine_id} />
          <div className="w-full h-px bg-[#1e223b]/60" />
          <TweakPanel machineId={machine.machine_id} />
        </div>

      </div>

      {/* Right Column: Live Metrics, 3D Digital Twin simulation, and Telemetry Trend Chart */}
      <div className="lg:col-span-2 flex flex-col gap-3 min-h-0 h-full overflow-y-auto">
        
        {/* Live metric cards */}
        <div className="shrink-0">
          <MachineCard dataRef={dataRef} machineId={machine.machine_id} />
        </div>

        {/* 3D Digital Twin Viewport */}
        <div className="bg-[#0d0f20]/90 border border-white/5 shadow-[0_20px_50px_rgba(0,0,0,0.4)] rounded-2xl p-4 relative flex flex-col flex-1 min-h-[220px] overflow-hidden select-none z-0">
          <div className="absolute top-4 left-4 z-10 bg-[#15172c] border border-white/5 px-3.5 py-1.5 rounded-xl shadow-sm">
            <span className="text-[11px] font-bold text-white tracking-wide uppercase font-sans">
              Digital Twin Live Simulation
            </span>
          </div>
          <div className="absolute top-4 right-4 z-10 bg-[#15172c] border border-white/5 px-3.5 py-1.5 rounded-xl shadow-sm">
            <StatusDot machineId={machine.machine_id} />
          </div>
          <Suspense fallback={
            <div className="h-full flex items-center justify-center text-slate-300 text-xs animate-pulse font-mono">
              Loading 3D Engine...
            </div>
          }>
            <Scene dataRef={dataRef} machineType={machine.type} />
          </Suspense>
        </div>

        {/* Telemetry trend chart */}
        <div className="bg-[#0d0f20]/90 border border-white/5 shadow-[0_20px_50px_rgba(0,0,0,0.4)] rounded-2xl p-4 shrink-0">
          <TelemetryChart data={historyData} height={140} />
        </div>

        {/* ML Accuracy & AI Logs — inline below chart */}
        <div className="flex items-center justify-end gap-3 shrink-0">
          <button 
            onClick={() => setShowAccuracy(true)}
            className="bg-[#0d0f20]/90 border border-[#1e223b] backdrop-blur-md text-[#e8eaed] py-2 px-4 rounded-2xl shadow-lg hover:border-[#3b75ff]/50 hover:text-white transition-all flex items-center gap-2 group cursor-pointer"
          >
            <span className="text-sm group-hover:scale-110 transition-transform">📊</span>
            <span className="text-[10px] font-bold uppercase font-mono">ML Accuracy</span>
          </button>
          <button 
            onClick={() => setShowLogs(true)}
            className="bg-[#0d0f20]/90 border border-[#1e223b] backdrop-blur-md text-[#e8eaed] py-2 px-4 rounded-2xl shadow-lg hover:border-[#3b75ff]/50 hover:text-white transition-all flex items-center gap-2 group cursor-pointer"
          >
            <span className="text-sm group-hover:scale-110 transition-transform">🤖</span>
            <span className="text-[10px] font-bold uppercase font-mono">AI Logs</span>
          </button>
        </div>

      </div>

      {/* Slide-over AI Logs Drawer */}
      {showLogs && (
        <div className="fixed inset-0 z-[100] flex justify-end">
          {/* Backdrop */}
          <div 
            className="absolute inset-0 bg-black/60 backdrop-blur-sm cursor-pointer animate-fade-up" 
            onClick={() => setShowLogs(false)} 
          />
          {/* Drawer Panel */}
          <div className="relative w-full max-w-[90vw] md:max-w-md bg-[#0a0b16]/95 border-l border-[#1e223b] h-full shadow-2xl flex flex-col animate-slide-in-right transform">
            <div className="flex items-center justify-between p-5 border-b border-[#1e223b]">
              <h2 className="text-[#e8eaed] font-bold tracking-wide flex items-center gap-2">
                 🤖 AI Diagnostics Log
              </h2>
              <button 
                onClick={() => setShowLogs(false)} 
                className="text-slate-300 hover:text-white p-2 rounded-xl hover:bg-white/5 transition-colors cursor-pointer"
              >
                ✕
              </button>
            </div>
            <div className="flex-1 overflow-hidden p-6 flex flex-col min-h-0">
              <div className="flex-1 flex flex-col min-h-0 bg-[#0d0f20]/50 border border-[#1e223b] rounded-2xl">
                <AIAlertLog machineId={machine.machine_id} />
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Slide-over Accuracy Matrix Drawer */}
      {showAccuracy && (
        <div className="fixed inset-0 z-[100] flex justify-end">
          {/* Backdrop */}
          <div 
            className="absolute inset-0 bg-black/60 backdrop-blur-sm cursor-pointer animate-fade-up" 
            onClick={() => setShowAccuracy(false)} 
          />
          {/* Drawer Panel */}
          <div className="relative w-full max-w-[90vw] md:max-w-2xl bg-[#0a0b16]/95 border-l border-[#1e223b] h-full shadow-2xl flex flex-col animate-slide-in-right transform">
            <div className="flex items-center justify-between p-5 border-b border-[#1e223b]">
              <h2 className="text-[#e8eaed] font-bold tracking-wide flex items-center gap-2">
                 📊 Component ML Accuracy
              </h2>
              <button 
                onClick={() => setShowAccuracy(false)} 
                className="text-slate-300 hover:text-white p-2 rounded-xl hover:bg-white/5 transition-colors cursor-pointer"
              >
                ✕
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-6 flex flex-col min-h-0">
              <div className="bg-[#0d0f20]/50 border border-[#1e223b] rounded-2xl p-6">
                <MLAccuracyMatrix machineId={machine.machine_id} />
              </div>
            </div>
          </div>
        </div>
      )}

    </div>
  )
}

// ── Main Dashboard ────────────────────────────────────────────────────────────
export default function EngineerDashboard() {
  const navigate        = useNavigate()
  const { token, user } = useAuthStore()
  const activeMachineId = useTelemetryStore((s) => s.activeMachineId)
  const setActiveMachine = useTelemetryStore((s) => s.setActiveMachine)
  const machines         = useTelemetryStore((s) => s.machines)
  const setMachines      = useTelemetryStore((s) => s.setMachines)
  const setFaultTypes    = useTelemetryStore((s) => s.setFaultTypes)
  const [loading, setLoading] = useState(machines.length === 0)

  // Auth guard
  useEffect(() => {
    if (!token) navigate('/login', { replace: true })
  }, [token, navigate])

  // Load machines and fault types on mount
  useEffect(() => {
    let active = true
    let timeoutId = null

    const loadMeta = async () => {
      try {
        const [mRes, fRes] = await Promise.all([
          machinesAPI.list(),
          machinesAPI.faults(),
        ])
        if (!active) return
        setMachines(mRes.data)
        setFaultTypes(fRes.data)
        setLoading(false)
        if (mRes.data.length > 0 && !activeMachineId) {
          setActiveMachine(mRes.data[0].machine_id)
        }
      } catch (e) {
        console.error('Failed to load machine metadata, retrying in 2s...', e)
        if (active) {
          timeoutId = setTimeout(loadMeta, 2000)
        }
      }
    }
    loadMeta()

    return () => {
      active = false
      if (timeoutId) clearTimeout(timeoutId)
    }
  }, [setMachines, setFaultTypes, setActiveMachine, activeMachineId])

  const machine = machines.find((m) => m.machine_id === activeMachineId) || machines[0]

  return (
    <div className="h-screen overflow-hidden flex flex-col" style={{ background: 'var(--bg-primary)' }}>
      <Header />

      {/* Main Content */}
      <main className="flex-1 px-6 py-3 flex flex-col min-h-0">
        <div className="w-full flex flex-col h-full gap-3">
          <button 
            onClick={() => navigate('/components')}
            className="flex items-center gap-2 text-slate-300 hover:text-[#8ab4f8] text-[11px] font-bold tracking-wide uppercase transition-colors group w-max shrink-0 cursor-pointer select-none"
          >
            <ArrowLeft size={13} className="group-hover:-translate-x-0.5 transition-transform" />
            BACK TO FLEET
          </button>

          {loading ? (
            <div className="flex-1 flex items-center justify-center text-slate-300 text-xs animate-pulse font-mono">
              Loading component data...
            </div>
          ) : !machine ? (
            <div className="flex-1 flex items-center justify-center text-red-400 font-mono">
              Component not found.
            </div>
          ) : (
            <>
              <SimulationView machine={machine} />
              <TweekToast machineId={machine.machine_id} />
            </>
          )}
        </div>
      </main>
    </div>
  )
}


