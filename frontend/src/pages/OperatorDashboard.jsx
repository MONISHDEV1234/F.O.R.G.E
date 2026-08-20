// pages/OperatorDashboard.jsx — Simplified Operator View
// Basic view: connection status, risk score per machine, alert log only.

import { useEffect, useState } from 'react'
import { useNavigate, useLocation } from 'react-router-dom'
import useAuthStore from '../state/authStore'
import useTelemetryStore from '../state/telemetryStore'
import { useSSEStream } from '../hooks/useSSEStream'
import { machinesAPI } from '../services/api'
import RiskGauge from '../components/RiskGauge'
import AIAlertLog from '../components/AIAlertLog'
import MLAccuracyMatrix from '../components/MLAccuracyMatrix'
import MachineCard from '../components/MachineCard'
import Header from '../components/Header'

function OperatorMachinePanel({ machineId }) {
  const navigate = useNavigate()
  const { dataRef } = useSSEStream(machineId)
  const riskScore   = useTelemetryStore((s) => s.riskScores[machineId] || 0)
  const status      = useTelemetryStore((s) => s.connectionStatus[machineId] || 'disconnected')

  return (
    <div 
      onClick={() => navigate(`/components/${machineId}`)}
      className="glass rounded-2xl p-5 flex flex-col gap-4 cursor-pointer hover:bg-slate-800/30 hover:border-slate-700/50 hover:shadow-lg active:scale-[0.995] transition-all duration-200 group border border-transparent"
    >
      <div className="flex items-center justify-between">
        <span className="text-sm font-bold font-mono text-slate-300 uppercase group-hover:text-amber-500 transition-colors">
          {machineId.replace('_', ' ')}
        </span>
        <div className="flex items-center gap-2">
          <div className="w-2 h-2 rounded-full"
            style={{
              background: status === 'connected' ? '#10b981' : '#475569',
              boxShadow: status === 'connected' ? '0 0 6px #10b981' : 'none',
            }}
          />
          <span className="text-xs font-mono text-slate-300">
            {status.toUpperCase()}
          </span>
        </div>
      </div>
      <div className="flex items-center gap-6 w-full">
        <div className="shrink-0">
          <RiskGauge score={riskScore} machineId={machineId} />
        </div>
        <div className="flex-1">
          <MachineCard dataRef={dataRef} machineId={machineId} />
        </div>
      </div>
    </div>
  )
}

export default function OperatorDashboard() {
  const navigate    = useNavigate()
  const location    = useLocation()
  const { token } = useAuthStore()
  const machines    = useTelemetryStore((s) => s.machines)
  const setMachines = useTelemetryStore((s) => s.setMachines)
  const [showLogs, setShowLogs] = useState(false)
  const [showAccuracy, setShowAccuracy] = useState(false)

  useEffect(() => {
    if (!token) navigate('/login', { replace: true })
  }, [token, navigate])

  useEffect(() => {
    let active = true
    let timeoutId = null

    const loadMeta = async () => {
      try {
        const r = await machinesAPI.list()
        if (!active) return
        setMachines(r.data)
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
  }, [setMachines])

  useEffect(() => {
    if (location.state?.scrollToMachine && machines.length > 0) {
      const mid = location.state.scrollToMachine
      // Clear navigation state
      window.history.replaceState({}, document.title)
      
      setTimeout(() => {
        const el = document.getElementById(`operator-machine-${mid}`)
        if (el) {
          el.scrollIntoView({ behavior: 'smooth', block: 'center' })
          el.classList.add('highlight-machine-panel')
          setTimeout(() => el.classList.remove('highlight-machine-panel'), 2000)
        }
      }, 100)
    }
  }, [location.state, machines])

  return (
    <div className="h-screen overflow-hidden flex flex-col" style={{ background: 'var(--bg-primary)' }}>
      <Header />

      <main className="flex-1 p-3 flex flex-col min-h-0">
        <div className="max-w-[1800px] mx-auto w-full flex flex-col flex-1 min-h-0 h-full">
          <div className="flex-1 flex flex-col gap-3 h-full overflow-y-auto min-h-0 pr-1">
            {machines.map((m) => (
              <div key={m.machine_id} id={`operator-machine-${m.machine_id}`} className="shrink-0 transition-all duration-300 rounded-2xl border border-transparent">
                <OperatorMachinePanel machineId={m.machine_id} />
              </div>
            ))}
            {machines.length === 0 && (
              <div className="glass rounded-2xl p-8 text-center text-slate-600 font-mono text-sm shrink-0">
                Connecting to FORGE backend...
              </div>
            )}
          </div>
        </div>
      </main>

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
                <AIAlertLog />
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
                 📊 Fleet ML Accuracy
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
                <MLAccuracyMatrix />
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Floating Action Buttons — top-right to avoid blocking chart */}
      <div className="fixed top-20 right-6 z-50 flex items-center gap-2">
        <button 
          onClick={() => setShowAccuracy(true)}
          className="bg-[#0d0f20]/90 border border-[#1e223b] backdrop-blur-md text-[#e8eaed] py-2 px-3.5 rounded-xl shadow-lg hover:border-[#3b75ff]/50 hover:text-white transition-all flex items-center gap-2 group cursor-pointer"
          title="ML Accuracy Matrix"
        >
          <span className="text-sm group-hover:scale-110 transition-transform">📊</span>
          <span className="text-[10px] font-bold uppercase font-mono hidden lg:inline">ML Accuracy</span>
        </button>

        <button 
          onClick={() => setShowLogs(true)}
          className="bg-[#0d0f20]/90 border border-[#1e223b] backdrop-blur-md text-[#e8eaed] py-2 px-3.5 rounded-xl shadow-lg hover:border-[#3b75ff]/50 hover:text-white transition-all flex items-center gap-2 group cursor-pointer"
          title="AI Diagnostic Logs"
        >
          <span className="text-sm group-hover:scale-110 transition-transform">🤖</span>
          <span className="text-[10px] font-bold uppercase font-mono hidden lg:inline">AI Logs</span>
        </button>
      </div>
    </div>
  )
}
