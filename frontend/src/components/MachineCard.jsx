// components/MachineCard.jsx — Live Metric Card
// Reads from dataRef via polling interval (requestAnimationFrame-based).
// Updates DOM directly to avoid React re-renders for high-frequency data.

import { useEffect, useRef } from 'react'
import useTelemetryStore from '../state/telemetryStore'

const METRIC_CONFIGS = {
  rpm: {
    label: 'Spindle RPM',
    unit: 'RPM',
    decimals: 0,
    color: '#1b55e2',
  },
  temperature: {
    label: 'Temperature',
    unit: '°C',
    decimals: 1,
    color: '#e28b1b',
  },
  vibration: {
    label: 'Vibration',
    unit: 'g',
    decimals: 3,
    color: '#1be295',
  },
  current: {
    label: 'Current Draw',
    unit: 'A',
    decimals: 2,
    color: '#a855f7',
  },
}

function MetricDisplay({ sensorKey, dataRef, machineId }) {
  const cfg = METRIC_CONFIGS[sensorKey]
  const valRef = useRef(null)
  const circleRef = useRef(null)
  const pctRef = useRef(null)
  const rafRef = useRef(null)

  // Retrieve machine metadata from state to read profile limits dynamically
  const activeMachineId = useTelemetryStore((s) => s.activeMachineId)
  const id = machineId || activeMachineId
  const machines = useTelemetryStore((s) => s.machines)
  const machine = machines.find((m) => m.machine_id === id)

  useEffect(() => {
    const tick = () => {
      const val = dataRef?.current?.[sensorKey] ?? 0
      if (valRef.current) {
        valRef.current.textContent = val.toFixed(cfg.decimals)
      }
      
      // Compute percentage dynamically based on actual machine profile bounds
      const minLimit = machine?.[sensorKey]?.min ?? 0
      const maxLimit = machine?.[sensorKey]?.max ?? 100
      const range = maxLimit - minLimit
      const pct = range > 0 ? Math.min(100, Math.max(0, ((val - minLimit) / range) * 100)) : 0

      // Update circular indicator (circumference = 151)
      if (circleRef.current) {
        const offset = 151 - (pct / 100) * 151
        circleRef.current.style.strokeDashoffset = offset
      }
      if (pctRef.current) {
        pctRef.current.textContent = `${Math.round(pct)}%`
      }
      rafRef.current = requestAnimationFrame(tick)
    }
    rafRef.current = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(rafRef.current)
  }, [sensorKey, dataRef, cfg.decimals, machine])

  return (
    <div
      className="rounded-2xl p-4 md:p-5 flex items-center justify-between shadow-md bg-[#12142a]/80 border border-[#252846]/60 relative select-none"
    >
      <div className="flex flex-col gap-1.5 pl-1.5">
        <span className="text-[11px] font-bold tracking-wide text-slate-300 uppercase block leading-normal">
          {cfg.label}
        </span>
        <div className="flex items-baseline gap-1.5 mt-1">
          <span
            ref={valRef}
            className="text-3xl font-extrabold text-white tracking-tight"
          >
            0
          </span>
          <span className="text-xs font-semibold text-slate-300">
            {cfg.unit}
          </span>
        </div>
        <span className="text-[11px] font-mono text-emerald-400 mt-2 bg-emerald-500/10 px-2.5 py-0.5 rounded-full border border-emerald-500/20 w-max font-bold">
          Operational
        </span>
      </div>

      {/* Radial Progress Circle */}
      <div className="relative w-16 h-16 flex items-center justify-center shrink-0">
        <svg className="w-full h-full transform -rotate-90">
          <circle
            cx="32"
            cy="32"
            r="24"
            stroke="#191b35"
            strokeWidth="3.5"
            fill="transparent"
          />
          <circle
            ref={circleRef}
            cx="32"
            cy="32"
            r="24"
            stroke={cfg.color}
            strokeWidth="3.5"
            fill="transparent"
            strokeDasharray="151"
            strokeDashoffset="151"
            strokeLinecap="round"
            style={{ transition: 'stroke-dashoffset 0.1s ease-out' }}
          />
        </svg>
        <span ref={pctRef} className="absolute text-[11px] font-bold text-white font-mono">
          0%
        </span>
      </div>
    </div>
  )
}

export default function MachineCard({ dataRef, machineId }) {
  return (
    <div className="flex flex-col gap-3">
      <div className="grid grid-cols-2 gap-3">
        {Object.keys(METRIC_CONFIGS).map((key) => (
          <MetricDisplay key={key} sensorKey={key} dataRef={dataRef} machineId={machineId} />
        ))}
      </div>
    </div>
  )
}
