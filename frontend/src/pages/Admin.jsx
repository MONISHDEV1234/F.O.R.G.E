// pages/Admin.jsx — Admin Control Panel
// Full-featured: Fleet Status + Live Machine Overrides + Fault Injection + ML Retraining + User CRUD + Machine CRUD

import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import useAuthStore from '../state/authStore'
import useTelemetryStore from '../state/telemetryStore'
import { machinesAPI, adminAPI } from '../services/api'
import Header from '../components/Header'
import MLAccuracyMatrix from '../components/MLAccuracyMatrix'
import { 
  Wrench, Shield, Database, Activity, RefreshCw, Cpu, 
  CheckCircle2, AlertTriangle, Play, Check, Users, Plus, 
  Trash2, UserPlus, Eye, EyeOff, Edit, X, BarChart3 
} from 'lucide-react'

export default function Admin() {
  const navigate = useNavigate()
  const { user, token } = useAuthStore()
  const machines = useTelemetryStore((s) => s.machines)
  const setMachines = useTelemetryStore((s) => s.setMachines)
  const faultTypes = useTelemetryStore((s) => s.faultTypes)
  const setFaultTypes = useTelemetryStore((s) => s.setFaultTypes)

  // Navigation tab state: 'fleet' | 'users' | 'machines'
  const [activeTab, setActiveTab] = useState('fleet')

  // Status and dynamic controls states (Fleet Overrides)
  const [machineStatuses, setMachineStatuses] = useState({}) // { machine_id: { ml_ready, fault } }
  const [tweaks, setTweaks] = useState({}) // { machine_id: { rpm, temperature, vibration, current } }
  const [selectedFaults, setSelectedFaults] = useState({}) // { machine_id: fault_name }
  const [actionStates, setActionStates] = useState({}) // { machine_id: { type, state } }
  const [loadingInitial, setLoadingInitial] = useState(true)

  // User Management State
  const [usersList, setUsersList] = useState([])
  const [loadingUsers, setLoadingUsers] = useState(false)
  const [userForm, setUserForm] = useState({ username: '', password: '', role: 'operator' })
  const [editingUser, setEditingUser] = useState(null) // { id, username, role, password }
  const [userError, setUserError] = useState('')
  const [userSuccess, setUserSuccess] = useState('')

  // Machine Management State
  const [machineForm, setMachineForm] = useState({ machine_id: '', name: '', type: 'cnc_mill', location: '' })
  const [machineError, setMachineError] = useState('')

  // ML Accuracy Modal State
  const [showMLModal, setShowMLModal] = useState(false)
  const [machineSuccess, setMachineSuccess] = useState('')

  // Auth guard
  useEffect(() => {
    if (!token) navigate('/login', { replace: true })
    if (user?.role !== 'admin') navigate('/operator', { replace: true })
  }, [token, user, navigate])

  // Load baseline machines & fault types
  const loadMeta = async () => {
    try {
      const [mRes, fRes] = await Promise.all([
        machinesAPI.list(),
        machinesAPI.faults(),
      ])
      setMachines(mRes.data)
      setFaultTypes(fRes.data)
      
      // Initialize tweaks from baseline values
      const initialTweaks = {}
      const initialFaults = {}
      mRes.data.forEach((m) => {
        initialTweaks[m.machine_id] = {
          rpm: m.rpm?.baseline || 0,
          temperature: m.temperature?.baseline || 0,
          vibration: m.vibration?.baseline || 0,
          current: m.current?.baseline || 0,
        }
        initialFaults[m.machine_id] = fRes.data[0]?.name || ''
      })
      setTweaks(initialTweaks)
      setSelectedFaults(initialFaults)
    } catch (e) {
      console.error('Failed to load baseline metadata:', e)
    }
  }

  // Poll active machine fault and ML readiness statuses
  const updateStatuses = async () => {
    if (machines.length === 0) return
    try {
      const statusPromises = machines.map((m) => 
        machinesAPI.status(m.machine_id).then((res) => ({
          machine_id: m.machine_id,
          ml_ready: res.data.ml_ready,
          fault: res.data.fault,
        }))
      )
      const results = await Promise.all(statusPromises)
      const statusMap = {}
      results.forEach((r) => {
        statusMap[r.machine_id] = {
          ml_ready: r.ml_ready,
          fault: r.fault,
        }
      })
      setMachineStatuses(statusMap)
    } catch (err) {
      console.error("Failed to fetch machine runtime statuses:", err)
    }
  };

  useEffect(() => {
    const init = async () => {
      await loadMeta()
      setLoadingInitial(false)
    }
    init()
  }, [])

  useEffect(() => {
    if (machines.length > 0) {
      updateStatuses()
      const interval = setInterval(updateStatuses, 4000)
      return () => clearInterval(interval)
    }
  }, [machines])

  // Load user directory when switching to user administration tab
  useEffect(() => {
    if (activeTab === 'users') {
      loadUsers()
    }
  }, [activeTab])

  // User management operations
  const loadUsers = async () => {
    setLoadingUsers(true)
    setUserError('')
    try {
      const res = await adminAPI.users.list()
      setUsersList(res.data || [])
    } catch (e) {
      setUserError('Failed to fetch user directory.')
    } finally {
      setLoadingUsers(false)
    }
  }

  const handleCreateUser = async (e) => {
    e.preventDefault()
    setUserError('')
    setUserSuccess('')
    if (!userForm.username || !userForm.password) {
      setUserError('Username and password are required.')
      return
    }
    try {
      await adminAPI.users.create(userForm)
      setUserSuccess(`User '${userForm.username}' created successfully.`)
      setUserForm({ username: '', password: '', role: 'operator' })
      loadUsers()
    } catch (err) {
      setUserError(err.response?.data?.error || 'Failed to create user.')
    }
  }

  const handleDeleteUser = async (userId) => {
    if (userId === user?.id) {
      setUserError('You cannot delete your own admin account.')
      return
    }
    if (!window.confirm('Are you sure you want to delete this user?')) return
    setUserError('')
    setUserSuccess('')
    try {
      await adminAPI.users.delete(userId)
      setUserSuccess('User deleted successfully.')
      loadUsers()
    } catch (err) {
      setUserError(err.response?.data?.error || 'Failed to delete user.')
    }
  }

  const handleUpdateUser = async (e) => {
    e.preventDefault()
    setUserError('')
    setUserSuccess('')
    try {
      await adminAPI.users.update(editingUser.id, {
        role: editingUser.role,
        password: editingUser.password || undefined
      })
      setUserSuccess(`User '${editingUser.username}' updated successfully.`)
      setEditingUser(null)
      loadUsers()
    } catch (err) {
      setUserError(err.response?.data?.error || 'Failed to update user.')
    }
  }

  // Machine registration operations
  const handleCreateMachine = async (e) => {
    e.preventDefault()
    setMachineError('')
    setMachineSuccess('')
    if (!machineForm.machine_id || !machineForm.name || !machineForm.location) {
      setMachineError('All machine parameters are required.')
      return
    }
    try {
      await adminAPI.machines.create(machineForm)
      setMachineSuccess(`Machine '${machineForm.name}' registered successfully.`)
      setMachineForm({ machine_id: '', name: '', type: 'cnc_mill', location: '' })
      await loadMeta()
    } catch (err) {
      setMachineError(err.response?.data?.error || 'Failed to register machine.')
    }
  }

  const handleDeleteMachine = async (machineId) => {
    if (!window.confirm(`Are you sure you want to delete machine '${machineId}'? All active streams and configuration files will be deleted.`)) return
    setMachineError('')
    setMachineSuccess('')
    try {
      await adminAPI.machines.delete(machineId)
      setMachineSuccess(`Machine '${machineId}' deregistered successfully.`)
      await loadMeta()
    } catch (err) {
      setMachineError(err.response?.data?.error || 'Failed to delete machine.')
    }
  }

  // Handler helpers for simulator actions
  const triggerAction = async (machineId, type, fn) => {
    setActionStates((prev) => ({
      ...prev,
      [machineId]: { type, state: 'busy' }
    }))
    try {
      await fn()
      setActionStates((prev) => ({
        ...prev,
        [machineId]: { type, state: 'success' }
      }))
      updateStatuses()
      setTimeout(() => {
        setActionStates((prev) => ({
          ...prev,
          [machineId]: null
        }))
      }, 3000)
    } catch (err) {
      console.error(`Action ${type} failed for ${machineId}:`, err)
      setActionStates((prev) => ({
        ...prev,
        [machineId]: null
      }))
    }
  }

  const handleTweakChange = (machineId, key, val) => {
    setTweaks((prev) => ({
      ...prev,
      [machineId]: {
        ...prev[machineId],
        [key]: val,
      }
    }))
  }

  const handleApplyTweaks = (machineId) => {
    const machineTweaks = tweaks[machineId]
    triggerAction(machineId, 'tweak', async () => {
      await machinesAPI.tweakProfile(machineId, machineTweaks)
    })
  }

  const handleInjectFault = (machineId) => {
    const fault = selectedFaults[machineId]
    if (!fault) return
    triggerAction(machineId, 'inject', async () => {
      await machinesAPI.injectFault(machineId, fault)
    })
  }

  const handleClearFault = (machineId) => {
    triggerAction(machineId, 'clear', async () => {
      await machinesAPI.clearFault(machineId)
    })
  }

  const handleRetrain = (machineId) => {
    triggerAction(machineId, 'retrain', async () => {
      await machinesAPI.retrain(machineId)
    })
  }

  // Compute overall stats
  const activeFaultsCount = Object.values(machineStatuses).filter(s => s.fault?.active).length
  const trainedModelsCount = Object.values(machineStatuses).filter(s => s.ml_ready).length

  return (
    <div className="min-h-screen flex flex-col" style={{ background: 'var(--bg-primary)' }}>
      <Header />

      {/* Main Content */}
      <main className="flex-1 p-4 max-w-[1800px] w-full mx-auto flex flex-col gap-4 min-h-0">
        
        {/* Title Header */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-[#8ab4f8]/10 flex items-center justify-center border border-[#8ab4f8]/20 shadow-md">
              <Shield className="text-[#8ab4f8] w-5 h-5" />
            </div>
            <div>
              <h1 className="text-xl font-bold tracking-tight text-[#e8eaed]">Admin Control Console</h1>
              <p className="text-[11px] font-mono tracking-wide" style={{ color: '#bdc1c6' }}>SYSTEM CONFIGURATIONS & COMPONENT OVERRIDES</p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <button 
              onClick={() => setShowMLModal(true)}
              className="flex items-center gap-1.5 py-1.5 rounded-xl border border-[#c58af9]/20 bg-[#c58af9]/10 text-[11px] font-bold font-mono text-[#c58af9] hover:bg-[#c58af9]/20 active:scale-95 transition-all select-none cursor-pointer tracking-normal"
              title="View ML Model Accuracy Matrix"
              style={{ paddingLeft: '16px', paddingRight: '16px' }}
            >
              <BarChart3 size={12} />
              ML ACCURACY
            </button>
            <button 
              onClick={() => {
                updateStatuses()
                if (activeTab === 'users') loadUsers()
              }}
              className="flex items-center gap-1.5 py-1.5 rounded-xl border border-white/5 bg-white/5 text-[11px] font-bold font-mono text-slate-300 hover:bg-white/10 active:scale-95 transition-all select-none cursor-pointer tracking-normal"
              style={{ paddingLeft: '16px', paddingRight: '16px' }}
            >
              <RefreshCw size={12} className="animate-spin-slow" />
              REFRESH
            </button>
          </div>
        </div>

        {/* Dashboard Status Overview */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {/* Card 1 */}
          <div className="glass rounded-2xl p-4 border flex items-center justify-between bg-[#303134] shadow-md border-white/5 relative">
            <div className="flex flex-col gap-0.5 pl-2">
              <span className="text-[11px] font-mono font-bold uppercase tracking-wide block leading-normal" style={{ color: '#bdc1c6' }}>MONITORED SYSTEMS</span>
              <span className="text-3xl font-black font-mono text-[#e8eaed]">{machines.length}</span>
            </div>
            <div className="w-12 h-12 rounded-full bg-slate-800/60 border border-slate-700/50 flex items-center justify-center">
              <Activity className="text-[#81c995] w-6 h-6" />
            </div>
          </div>

          {/* Card 2 */}
          <div className="glass rounded-2xl p-4 border flex items-center justify-between bg-[#303134] shadow-md border-white/5 relative">
            <div className="flex flex-col gap-0.5 pl-2">
              <span className="text-[11px] font-mono font-bold uppercase tracking-wide block leading-normal" style={{ color: '#bdc1c6' }}>ML MODELS READY</span>
              <span className="text-3xl font-black font-mono text-[#e8eaed]">
                {loadingInitial ? '...' : `${trainedModelsCount} / ${machines.length}`}
              </span>
            </div>
            <div className="w-12 h-12 rounded-full bg-slate-800/60 border border-slate-700/50 flex items-center justify-center">
              <Cpu className="text-[#8ab4f8] w-6 h-6 animate-pulse" />
            </div>
          </div>

          {/* Card 3 */}
          <div className="glass rounded-2xl p-4 border flex items-center justify-between bg-[#303134] shadow-md border-white/5 relative">
            <div className="flex flex-col gap-0.5 pl-2">
              <span className="text-[11px] font-mono font-bold uppercase tracking-wide block leading-normal" style={{ color: '#bdc1c6' }}>ACTIVE FAULTS INJECTED</span>
              <span className={`text-3xl font-black font-mono ${activeFaultsCount > 0 ? 'text-[#ee675c]' : 'text-slate-300'}`}>
                {loadingInitial ? '...' : activeFaultsCount}
              </span>
            </div>
            <div className={`w-12 h-12 rounded-full border flex items-center justify-center ${activeFaultsCount > 0 ? 'bg-[#ee675c]/10 border-[#ee675c]/25 text-[#ee675c]' : 'bg-slate-800/60 border-slate-700/50 text-slate-300'}`}>
              <AlertTriangle className="w-6 h-6" />
            </div>
          </div>
        </div>

        {/* Dynamic Glass Tabs Selector */}
        <div className="flex gap-2 bg-slate-900/40 p-1 rounded-2xl border border-white/5 w-max select-none shadow-inner shrink-0">
          <button
            onClick={() => setActiveTab('fleet')}
            className={`py-2 rounded-xl text-xs font-mono font-bold transition-all cursor-pointer border tracking-normal ${
              activeTab === 'fleet' 
                ? 'bg-[#8ab4f8]/10 border-[#8ab4f8]/20 shadow-sm' 
                : 'hover:text-[#e8eaed] bg-transparent border-transparent'
            }`}
            style={{ paddingLeft: '22px', paddingRight: '22px', color: activeTab === 'fleet' ? '#8ab4f8' : '#bdc1c6' }}
          >
            FLEET OVERRIDES
          </button>
          <button
            onClick={() => setActiveTab('users')}
            className={`py-2 rounded-xl text-xs font-mono font-bold transition-all cursor-pointer border tracking-normal ${
              activeTab === 'users' 
                ? 'bg-[#8ab4f8]/10 border-[#8ab4f8]/20 shadow-sm' 
                : 'hover:text-[#e8eaed] bg-transparent border-transparent'
            }`}
            style={{ paddingLeft: '22px', paddingRight: '22px', color: activeTab === 'users' ? '#8ab4f8' : '#bdc1c6' }}
          >
            USER DIRECTORY
          </button>
          <button
            onClick={() => setActiveTab('machines')}
            className={`py-2 rounded-xl text-xs font-mono font-bold transition-all cursor-pointer border tracking-normal ${
              activeTab === 'machines' 
                ? 'bg-[#8ab4f8]/10 border-[#8ab4f8]/20 shadow-sm' 
                : 'hover:text-[#e8eaed] bg-transparent border-transparent'
            }`}
            style={{ paddingLeft: '22px', paddingRight: '22px', color: activeTab === 'machines' ? '#8ab4f8' : '#bdc1c6' }}
          >
            MACHINE INVENTORY
          </button>
        </div>

        {/* Tab 1: FLEET OVERRIDES */}
        {activeTab === 'fleet' && (
          <div className="glass rounded-2xl border border-white/5 bg-[#303134] shadow-md overflow-hidden flex-1 flex flex-col min-h-0">
            <div className="px-4 py-3 border-b border-white/5 flex items-center justify-between shrink-0">
              <h3 className="text-xs font-bold tracking-wide text-[#8ab4f8] flex items-center gap-1.5">
                <Database size={14} /> FLEET OVERRIDES & FAULT SIMULATORS
              </h3>
              <span className="text-[11px] font-mono text-slate-300 bg-white/5 px-2 py-0.5 rounded-md">
                WAL database sync enabled
              </span>
            </div>

            <div className="flex-1 overflow-auto">
              {loadingInitial ? (
                <div className="h-full flex items-center justify-center text-xs text-slate-300 font-mono animate-pulse">
                  Bootstrapping fleet variables...
                </div>
              ) : (
                <table className="w-full text-left border-collapse min-w-[1100px]">
                  <thead>
                    <tr className="border-b border-white/5 bg-slate-900/10 text-[11px] font-mono text-slate-300 uppercase tracking-wide">
                      <th className="p-4">Component Details</th>
                      <th className="p-4">ML Engine</th>
                      <th className="p-4">Operational Status</th>
                      <th className="p-4 w-[280px]">Simulation Overrides</th>
                      <th className="p-4 text-right">Simulation Controls</th>
                    </tr>
                  </thead>
                  <tbody>
                    {machines.map((m) => {
                      const status = machineStatuses[m.machine_id] || {}
                      const actState = actionStates[m.machine_id]
                      const currentTweaks = tweaks[m.machine_id] || {}

                      return (
                        <tr key={m.machine_id} className="border-b border-white/5 hover:bg-white/1 flex-row transition-colors">
                          {/* Name & Location */}
                          <td className="p-4">
                            <div 
                              onClick={() => navigate(`/components/${m.machine_id}`)}
                              className="flex flex-col gap-0.5 cursor-pointer group/item select-none"
                            >
                              <span className="text-xs font-bold text-[#e8eaed] group-hover/item:text-[#8ab4f8] transition-colors">{m.name}</span>
                              <span className="text-[11px] text-slate-300 font-mono">{m.location}</span>
                              <span className="text-[11px] text-[#8ab4f8] font-mono uppercase bg-[#8ab4f8]/5 px-1.5 py-0.5 rounded w-max mt-1 group-hover/item:bg-[#8ab4f8]/10 transition-colors">
                                {m.type.replace('_', ' ')}
                              </span>
                            </div>
                          </td>

                          {/* ML State */}
                          <td className="p-4">
                            {status.ml_ready ? (
                              <span className="inline-flex items-center gap-1 text-[11px] font-bold text-[#81c995] font-mono">
                                <CheckCircle2 size={12} /> CALIBRATED
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 text-[11px] font-bold text-[#fdd663] font-mono animate-pulse">
                                <RefreshCw size={12} className="animate-spin-slow" /> RE-TRAINING...
                              </span>
                            )}
                          </td>

                          {/* Fault Status */}
                          <td className="p-4">
                            {status.fault?.active ? (
                              <div className="flex flex-col gap-0.5">
                                <span className="inline-flex items-center gap-1 text-[11px] font-bold text-[#ee675c] font-mono bg-[#ee675c]/10 px-2 py-0.5 rounded-full border border-[#ee675c]/20 w-max">
                                  ⚡ ANOMALY: {status.fault.label}
                                </span>
                                <span className="text-[11px] text-slate-300 font-mono mt-0.5">
                                  Elapsed: {Math.round(status.fault.elapsed_s)}s / {status.fault.duration_s}s
                                </span>
                              </div>
                            ) : (
                              <span className="inline-flex items-center gap-1 text-[11px] font-bold text-slate-300 font-mono bg-slate-800/40 px-2 py-0.5 rounded-full border border-slate-700/30">
                                ● NOMINAL
                              </span>
                            )}
                          </td>

                          {/* Parameter Overrides */}
                          <td className="p-4">
                            <div className="flex flex-col gap-1.5 max-w-[280px]">
                              <div className="grid grid-cols-2 gap-1.5">
                                <div className="flex items-center justify-between bg-[#202124]/40 px-2 py-1 rounded border border-white/5">
                                  <span className="text-[11px] font-mono text-slate-300">RPM:</span>
                                  <input
                                    type="number"
                                    value={currentTweaks.rpm || 0}
                                    onChange={(e) => handleTweakChange(m.machine_id, 'rpm', e.target.value)}
                                    className="w-16 bg-transparent text-right font-mono text-[11px] text-[#e8eaed] focus:outline-none"
                                  />
                                </div>
                                <div className="flex items-center justify-between bg-[#202124]/40 px-2 py-1 rounded border border-white/5">
                                  <span className="text-[11px] font-mono text-slate-300">TEMP:</span>
                                  <input
                                    type="number"
                                    value={currentTweaks.temperature || 0}
                                    onChange={(e) => handleTweakChange(m.machine_id, 'temperature', e.target.value)}
                                    className="w-16 bg-transparent text-right font-mono text-[11px] text-[#e8eaed] focus:outline-none"
                                  />
                                </div>
                              </div>
                              <div className="grid grid-cols-2 gap-1.5">
                                <div className="flex items-center justify-between bg-[#202124]/40 px-2 py-1 rounded border border-white/5">
                                  <span className="text-[11px] font-mono text-slate-300">VIBE:</span>
                                  <input
                                    type="number"
                                    step="0.01"
                                    value={currentTweaks.vibration || 0}
                                    onChange={(e) => handleTweakChange(m.machine_id, 'vibration', e.target.value)}
                                    className="w-16 bg-transparent text-right font-mono text-[11px] text-[#e8eaed] focus:outline-none"
                                  />
                                </div>
                                <div className="flex items-center justify-between bg-[#202124]/40 px-2 py-1 rounded border border-white/5">
                                  <span className="text-[11px] font-mono text-slate-300">CURR:</span>
                                  <input
                                    type="number"
                                    value={currentTweaks.current || 0}
                                    onChange={(e) => handleTweakChange(m.machine_id, 'current', e.target.value)}
                                    className="w-16 bg-transparent text-right font-mono text-[11px] text-[#e8eaed] focus:outline-none"
                                  />
                                </div>
                              </div>

                              <button
                                onClick={() => handleApplyTweaks(m.machine_id)}
                                disabled={actState?.type === 'tweak' && actState.state === 'busy'}
                                className={`w-full py-1 rounded text-[11px] font-bold font-mono tracking-wide uppercase border transition-all cursor-pointer ${
                                  actState?.type === 'tweak' && actState.state === 'busy'
                                    ? 'text-yellow-400 bg-yellow-500/10 border-yellow-500/20'
                                    : actState?.type === 'tweak' && actState.state === 'success'
                                    ? 'text-emerald-400 bg-emerald-500/20 border-emerald-500/50'
                                    : 'text-slate-300 bg-white/5 border-white/10 hover:bg-white/10 active:scale-98'
                                }`}
                              >
                                {actState?.type === 'tweak' && actState.state === 'busy' && '⚡ Applying...'}
                                {actState?.type === 'tweak' && actState.state === 'success' && '✅ Baseline Applied'}
                                {(!actState || actState.type !== 'tweak') && '🔧 Apply Override Tweaks'}
                              </button>
                            </div>
                          </td>

                          {/* Interactive Controls */}
                          <td className="p-4">
                            <div className="flex flex-col gap-2 items-end justify-center">
                              {/* Fault Injector Dropdown Selection */}
                              <div className="flex items-center gap-1.5">
                                <select
                                  value={selectedFaults[m.machine_id] || ''}
                                  onChange={(e) => setSelectedFaults(prev => ({ ...prev, [m.machine_id]: e.target.value }))}
                                  className="bg-[#202124] border border-[#3c4043] rounded-lg px-2 py-1.5 text-[11px] font-mono font-bold text-[#e8eaed] focus:outline-none shadow-inner"
                                >
                                  {faultTypes.map((ft) => (
                                    <option key={ft.name} value={ft.name}>
                                      {ft.label}
                                    </option>
                                  ))}
                                </select>
                                
                                <button
                                  onClick={() => handleInjectFault(m.machine_id)}
                                  disabled={status.fault?.active || (actState?.type === 'inject' && actState.state === 'busy')}
                                  className={`flex items-center gap-1 px-3 py-1.5 rounded-lg border text-[11px] font-bold uppercase cursor-pointer select-none transition-all ${
                                    status.fault?.active
                                      ? 'text-slate-600 bg-slate-800/10 border-slate-800/20 cursor-not-allowed'
                                      : actState?.type === 'inject' && actState.state === 'busy'
                                      ? 'text-yellow-400 bg-yellow-500/10 border-yellow-500/20'
                                      : 'text-rose-400 bg-rose-500/10 border-rose-500/20 hover:bg-rose-500/20 active:scale-95'
                                  }`}
                                >
                                  <Play size={11} />
                                  Inject
                                </button>
                              </div>

                              {/* Supplementary Actions Row */}
                              <div className="flex items-center gap-2">
                                {/* Clear Fault Button */}
                                {status.fault?.active && (
                                  <button
                                    onClick={() => handleClearFault(m.machine_id)}
                                    disabled={actState?.type === 'clear' && actState.state === 'busy'}
                                    className="px-2.5 py-1 rounded text-[11px] font-bold uppercase border cursor-pointer select-none transition-all
                                               text-emerald-400 bg-emerald-500/10 border-emerald-500/20 hover:bg-emerald-500/20 active:scale-95"
                                  >
                                    {actState?.type === 'clear' && actState.state === 'busy' ? '⚡ Clearing...' : '🔧 Reset System'}
                                  </button>
                                )}

                                {/* ML Model Retraining Button */}
                                <button
                                  onClick={() => handleRetrain(m.machine_id)}
                                  disabled={actState?.type === 'retrain' && actState.state === 'busy'}
                                  className={`px-2.5 py-1 rounded text-[11px] font-bold uppercase border cursor-pointer select-none transition-all ${
                                    actState?.type === 'retrain' && actState.state === 'busy'
                                      ? 'text-yellow-400 bg-yellow-500/10 border-yellow-500/20'
                                      : actState?.type === 'retrain' && actState.state === 'success'
                                      ? 'text-emerald-400 bg-emerald-500/20 border-emerald-500/50'
                                      : 'text-sky-400 bg-sky-500/10 border-sky-500/20 hover:bg-sky-500/20 active:scale-95'
                                  }`}
                                >
                                  {actState?.type === 'retrain' && actState.state === 'busy' && '⚡ Calibrating...'}
                                  {actState?.type === 'retrain' && actState.state === 'success' && '✅ Calibrated!'}
                                  {(!actState || actState.type !== 'retrain') && '🔄 Retrain ML Model'}
                                </button>
                              </div>
                            </div>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              )}
            </div>
          </div>
        )}

        {/* Tab 2: USER DIRECTORY */}
        {activeTab === 'users' && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 flex-1 min-h-0">
            {/* User List Table */}
            <div className="lg:col-span-2 glass rounded-2xl border border-white/5 bg-[#303134] shadow-md flex flex-col overflow-hidden min-h-[350px]">
              <div className="px-4 py-3 border-b border-white/5 flex items-center justify-between shrink-0 bg-slate-900/10">
                <h3 className="text-xs font-bold tracking-wide text-[#8ab4f8] flex items-center gap-1.5">
                  <Users size={14} /> REGISTERED OPERATORS & SECURITY ACCOUNTS
                </h3>
              </div>

              {userError && (
                <div className="mx-4 mt-3 p-3 bg-red-500/10 border border-red-500/20 rounded-xl text-red-400 text-xs font-mono flex items-center gap-2">
                  <AlertTriangle size={14} /> {userError}
                </div>
              )}

              {userSuccess && (
                <div className="mx-4 mt-3 p-3 bg-emerald-500/10 border border-emerald-500/20 rounded-xl text-emerald-400 text-xs font-mono flex items-center gap-2">
                  <CheckCircle2 size={14} /> {userSuccess}
                </div>
              )}

              <div className="flex-1 overflow-auto p-4">
                {loadingUsers ? (
                  <div className="h-full flex items-center justify-center text-xs text-slate-300 font-mono animate-pulse">
                    Querying credentials directory...
                  </div>
                ) : (
                  <table className="w-full text-left border-collapse">
                    <thead>
                      <tr className="border-b border-white/5 bg-slate-900/10 text-[11px] font-mono text-slate-300 uppercase tracking-wide">
                        <th className="p-3">Username</th>
                        <th className="p-3">System Role</th>
                        <th className="p-3">Created At</th>
                        <th className="p-3 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {usersList.map((u) => (
                        <tr key={u.id} className="border-b border-white/5 hover:bg-white/1 transition-colors">
                          <td className="p-3 font-medium text-[#e8eaed] text-xs">{u.username}</td>
                          <td className="p-3">
                            <span className={`text-[11px] font-mono font-bold uppercase px-2 py-0.5 rounded-full border ${
                              u.role === 'admin' 
                                ? 'text-[#ee675c] bg-[#ee675c]/10 border-[#ee675c]/20' 
                                : u.role === 'engineer' 
                                ? 'text-[#8ab4f8] bg-[#8ab4f8]/10 border-[#8ab4f8]/20' 
                                : 'text-[#81c995] bg-[#81c995]/10 border-[#81c995]/20'
                            }`}>
                              {u.role}
                            </span>
                          </td>
                          <td className="p-3 text-[11px] text-slate-300 font-mono">
                            {new Date(u.created_at).toLocaleString()}
                          </td>
                          <td className="p-3 text-right">
                            <div className="flex items-center justify-end gap-1.5">
                              <button
                                onClick={() => setEditingUser({ id: u.id, username: u.username, role: u.role, password: '' })}
                                className="p-1 rounded bg-white/5 border border-white/5 hover:bg-white/10 active:scale-95 transition-all text-slate-300 cursor-pointer"
                                title="Edit User"
                              >
                                <Edit size={12} />
                              </button>
                              <button
                                onClick={() => handleDeleteUser(u.id)}
                                disabled={u.id === user?.id}
                                className={`p-1 rounded border transition-all cursor-pointer ${
                                  u.id === user?.id
                                    ? 'text-slate-600 bg-slate-800/20 border-transparent cursor-not-allowed'
                                    : 'text-rose-400 bg-rose-500/10 border-rose-500/20 hover:bg-rose-500/20 active:scale-95'
                                }`}
                                title={u.id === user?.id ? "Logged-in user cannot be deleted" : "Delete User"}
                              >
                                <Trash2 size={12} />
                              </button>
                            </div>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>

            {/* User Form Box */}
            <div className="glass rounded-2xl border border-white/5 bg-[#303134] p-5 shadow-md flex flex-col gap-4 select-none shrink-0 h-max">
              {editingUser ? (
                <form onSubmit={handleUpdateUser} className="flex flex-col gap-4">
                  <div className="flex items-center justify-between border-b border-white/5 pb-2">
                    <h4 className="text-xs font-mono font-bold text-[#fdd663] uppercase">Edit Account: {editingUser.username}</h4>
                    <button 
                      type="button" 
                      onClick={() => setEditingUser(null)}
                      className="text-slate-300 hover:text-slate-200 transition-colors"
                    >
                      <X size={14} />
                    </button>
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <label className="text-[11px] font-mono font-bold text-slate-300 uppercase">System Role</label>
                    <select
                      value={editingUser.role}
                      onChange={(e) => setEditingUser({ ...editingUser, role: e.target.value })}
                      className="bg-[#202124] border border-[#3c4043] rounded-lg px-3 py-2 text-xs font-mono font-bold text-[#e8eaed]"
                    >
                      <option value="operator">Operator</option>
                      <option value="engineer">Engineer</option>
                      <option value="admin">Administrator</option>
                    </select>
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <label className="text-[11px] font-mono font-bold text-slate-300 uppercase">New Password (leave blank to keep current)</label>
                    <input
                      type="password"
                      placeholder="••••••••"
                      value={editingUser.password}
                      onChange={(e) => setEditingUser({ ...editingUser, password: e.target.value })}
                      className="bg-[#202124] border border-[#3c4043] rounded-lg px-3 py-2 text-xs text-[#e8eaed] focus:outline-none"
                    />
                  </div>

                  <button
                    type="submit"
                    className="w-full mt-2 py-2 px-3 bg-[#fdd663]/10 border border-[#fdd663]/20 hover:bg-[#fdd663]/20 text-[#fdd663] font-mono font-bold text-xs rounded-xl cursor-pointer active:scale-98 transition-all"
                  >
                    APPLY CHANGES
                  </button>
                </form>
              ) : (
                <form onSubmit={handleCreateUser} className="flex flex-col gap-4">
                  <h4 className="text-xs font-mono font-bold text-[#8ab4f8] uppercase border-b border-white/5 pb-2 flex items-center gap-1.5">
                    <UserPlus size={14} /> CREATE NEW ACCOUNT
                  </h4>

                  <div className="flex flex-col gap-1.5">
                    <label className="text-[11px] font-mono font-bold text-slate-300 uppercase">Username</label>
                    <input
                      type="text"
                      placeholder="operator_name"
                      value={userForm.username}
                      onChange={(e) => setUserForm({ ...userForm, username: e.target.value })}
                      className="bg-[#202124] border border-[#3c4043] rounded-lg px-3 py-2 text-xs text-[#e8eaed] focus:outline-none font-mono"
                    />
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <label className="text-[11px] font-mono font-bold text-slate-300 uppercase">Password</label>
                    <input
                      type="password"
                      placeholder="••••••••"
                      value={userForm.password}
                      onChange={(e) => setUserForm({ ...userForm, password: e.target.value })}
                      className="bg-[#202124] border border-[#3c4043] rounded-lg px-3 py-2 text-xs text-[#e8eaed] focus:outline-none"
                    />
                  </div>

                  <div className="flex flex-col gap-1.5">
                    <label className="text-[11px] font-mono font-bold text-slate-300 uppercase">System Role</label>
                    <select
                      value={userForm.role}
                      onChange={(e) => setUserForm({ ...userForm, role: e.target.value })}
                      className="bg-[#202124] border border-[#3c4043] rounded-lg px-3 py-2 text-xs font-mono font-bold text-[#e8eaed]"
                    >
                      <option value="operator">Operator</option>
                      <option value="engineer">Engineer</option>
                      <option value="admin">Administrator</option>
                    </select>
                  </div>

                  <button
                    type="submit"
                    className="w-full mt-2 py-2 px-3 bg-[#8ab4f8]/10 border border-[#8ab4f8]/20 hover:bg-[#8ab4f8]/20 text-[#8ab4f8] font-mono font-bold text-xs rounded-xl cursor-pointer active:scale-98 transition-all"
                  >
                    ADD USER
                  </button>
                </form>
              )}
            </div>
          </div>
        )}

        {/* Tab 3: MACHINE INVENTORY */}
        {activeTab === 'machines' && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 flex-1 min-h-0">
            {/* Machine Registry List Table */}
            <div className="lg:col-span-2 glass rounded-2xl border border-white/5 bg-[#303134] shadow-md flex flex-col overflow-hidden min-h-[350px]">
              <div className="px-4 py-3 border-b border-white/5 flex items-center justify-between shrink-0 bg-slate-900/10">
                <h3 className="text-xs font-bold tracking-wide text-[#8ab4f8] flex items-center gap-1.5">
                  <Database size={14} /> ACTIVE MONITORED FLEET INVENTORY
                </h3>
              </div>

              {machineError && (
                <div className="mx-4 mt-3 p-3 bg-red-500/10 border border-red-500/20 rounded-xl text-red-400 text-xs font-mono flex items-center gap-2">
                  <AlertTriangle size={14} /> {machineError}
                </div>
              )}

              {machineSuccess && (
                <div className="mx-4 mt-3 p-3 bg-emerald-500/10 border border-emerald-500/20 rounded-xl text-emerald-400 text-xs font-mono flex items-center gap-2">
                  <CheckCircle2 size={14} /> {machineSuccess}
                </div>
              )}

              <div className="flex-1 overflow-auto p-4">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-white/5 bg-slate-900/10 text-[11px] font-mono text-slate-300 uppercase tracking-wide">
                      <th className="p-3">Machine ID</th>
                      <th className="p-3">Name</th>
                      <th className="p-3">Device Type</th>
                      <th className="p-3">Station Location</th>
                      <th className="p-3 text-right">Deregister</th>
                    </tr>
                  </thead>
                  <tbody>
                    {machines.map((m) => (
                      <tr key={m.machine_id} className="border-b border-white/5 hover:bg-white/1 transition-colors group/row">
                        <td 
                          onClick={() => navigate(`/components/${m.machine_id}`)}
                          className="p-3 font-mono font-bold text-[#8ab4f8] hover:text-[#8ab4f8]/80 text-xs cursor-pointer select-none"
                        >
                          {m.machine_id}
                        </td>
                        <td 
                          onClick={() => navigate(`/components/${m.machine_id}`)}
                          className="p-3 text-xs text-[#e8eaed] hover:text-[#8ab4f8] font-medium cursor-pointer select-none"
                        >
                          {m.name}
                        </td>
                        <td className="p-3 text-[11px] text-slate-300 font-mono capitalize">
                          {m.type.replace('_', ' ')}
                        </td>
                        <td className="p-3 text-xs text-slate-300">{m.location}</td>
                        <td className="p-3 text-right">
                          <button
                            onClick={() => handleDeleteMachine(m.machine_id)}
                            className="p-1 rounded border text-rose-400 bg-rose-500/10 border-rose-500/20 hover:bg-rose-500/20 active:scale-95 transition-all cursor-pointer"
                            title="Deregister Machine"
                          >
                            <Trash2 size={12} />
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Machine Registration Form */}
            <div className="glass rounded-2xl border border-white/5 bg-[#303134] p-5 shadow-md flex flex-col gap-4 select-none shrink-0 h-max">
              <form onSubmit={handleCreateMachine} className="flex flex-col gap-4">
                <h4 className="text-xs font-mono font-bold text-[#81c995] uppercase border-b border-white/5 pb-2 flex items-center gap-1.5">
                  <Plus size={14} /> REGISTER INDUSTRIAL MACHINE
                </h4>

                <div className="flex flex-col gap-1.5">
                  <label className="text-[11px] font-mono font-bold text-slate-300 uppercase">Machine ID</label>
                  <input
                    type="text"
                    placeholder="cnc_mill_02"
                    value={machineForm.machine_id}
                    onChange={(e) => setMachineForm({ ...machineForm, machine_id: e.target.value })}
                    className="bg-[#202124] border border-[#3c4043] rounded-lg px-3 py-2 text-xs text-[#e8eaed] focus:outline-none font-mono"
                  />
                </div>

                <div className="flex flex-col gap-1.5">
                  <label className="text-[11px] font-mono font-bold text-slate-300 uppercase">Display Name</label>
                  <input
                    type="text"
                    placeholder="CNC Mill Beta"
                    value={machineForm.name}
                    onChange={(e) => setMachineForm({ ...machineForm, name: e.target.value })}
                    className="bg-[#202124] border border-[#3c4043] rounded-lg px-3 py-2 text-xs text-[#e8eaed] focus:outline-none"
                  />
                </div>

                <div className="flex flex-col gap-1.5">
                  <label className="text-[11px] font-mono font-bold text-slate-300 uppercase">Machine Type</label>
                  <select
                    value={machineForm.type}
                    onChange={(e) => setMachineForm({ ...machineForm, type: e.target.value })}
                    className="bg-[#202124] border border-[#3c4043] rounded-lg px-3 py-2 text-xs font-mono font-bold text-[#e8eaed]"
                  >
                    <option value="cnc_mill">CNC Mill</option>
                    <option value="lathe">Lathe</option>
                    <option value="drill">Industrial Drill</option>
                    <option value="conveyor">Conveyor Belt</option>
                    <option value="pump">Centrifugal Pump</option>
                  </select>
                </div>

                <div className="flex flex-col gap-1.5">
                  <label className="text-[11px] font-mono font-bold text-slate-300 uppercase">Bay/Station Location</label>
                  <input
                    type="text"
                    placeholder="Bay A — Station 2"
                    value={machineForm.location}
                    onChange={(e) => setMachineForm({ ...machineForm, location: e.target.value })}
                    className="bg-[#202124] border border-[#3c4043] rounded-lg px-3 py-2 text-xs text-[#e8eaed] focus:outline-none"
                  />
                </div>

                <button
                  type="submit"
                  className="w-full mt-2 py-2 px-3 bg-[#81c995]/10 border border-[#81c995]/20 hover:bg-[#81c995]/20 text-[#81c995] font-mono font-bold text-xs rounded-xl cursor-pointer active:scale-98 transition-all"
                >
                  REGISTER SYSTEM
                </button>
              </form>
            </div>
          </div>
        )}
      </main>

      {/* ML Accuracy Modal */}
      {showMLModal && (
        <div 
          onClick={() => setShowMLModal(false)}
          className="fixed inset-0 z-[100] flex items-center justify-center bg-black/70 backdrop-blur-md p-4 animate-fade-up"
        >
          <div 
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-5xl max-h-[85vh] bg-[#1a1c2e] border border-[#c58af9]/20 rounded-[32px] shadow-[0_25px_60px_rgba(0,0,0,0.8)] flex flex-col overflow-hidden"
          >
            {/* Modal Header */}
            <div className="flex items-center justify-between px-8 py-5 border-b border-white/5 shrink-0">
              <div className="flex items-center gap-3">
                <div className="w-10 h-10 rounded-xl bg-[#c58af9]/10 border border-[#c58af9]/20 flex items-center justify-center">
                  <BarChart3 className="text-[#c58af9] w-5 h-5" />
                </div>
                <div>
                  <h2 className="text-lg font-extrabold text-white tracking-tight">ML Model Accuracy Matrix</h2>
                  <p className="text-[11px] font-mono text-slate-300 tracking-wide mt-0.5">
                    ISOLATION FOREST CONFUSION MATRIX
                  </p>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button 
                  onClick={() => setShowMLModal(false)}
                  className="p-2 rounded-xl border border-white/5 bg-white/5 hover:bg-white/10 active:scale-95 transition-all text-slate-300 hover:text-white cursor-pointer"
                >
                  <X size={14} />
                </button>
              </div>
            </div>

            {/* Modal Body */}
            <div className="flex-1 overflow-y-auto p-8">
              <MLAccuracyMatrix />
            </div>
          </div>
        </div>
      )}

      {/* Status Footer */}
      <footer className="px-6 py-2 border-t border-slate-800/40 flex items-center justify-between select-none shrink-0">
        <span className="text-xs font-mono text-slate-700">
          F.O.R.G.E Admin Suite · Phase 3 · Credentials & Machine CRUD enabled · WAL-mode
        </span>
        <button 
          onClick={() => navigate('/engineer')}
          className="text-xs font-mono text-slate-300 hover:text-[#8ab4f8] transition-colors cursor-pointer"
        >
          Exit Admin Mode
        </button>
      </footer>
    </div>
  )
}
