import { useState, useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { Cpu } from 'lucide-react'
import { adminAPI } from '../services/api'

export default function MLAccuracyMatrix({ machineId = null }) {
  const navigate = useNavigate()
  const [mlMetrics, setMlMetrics] = useState(null)
  const [loadingML, setLoadingML] = useState(true)

  useEffect(() => {
    let active = true
    const fetchMetrics = async () => {
      try {
        setLoadingML(true)
        const res = await adminAPI.mlMetrics()
        if (active) {
          setMlMetrics(res.data)
        }
      } catch (err) {
        console.error("Failed to fetch ML metrics", err)
      } finally {
        if (active) setLoadingML(false)
      }
    }
    fetchMetrics()
    return () => { active = false }
  }, [])

  if (loadingML) {
    return (
      <div className="flex flex-col items-center justify-center py-20 gap-4 h-full">
        <div className="w-10 h-10 border-4 border-[#c58af9]/20 border-t-[#c58af9] rounded-full animate-spin" />
        <span className="text-xs font-mono text-slate-300 tracking-wide">COMPUTING CONFUSION MATRIX...</span>
      </div>
    )
  }

  if (!mlMetrics) {
    return (
      <div className="flex items-center justify-center py-20 text-sm text-slate-300 font-mono h-full">
        No metrics data available.
      </div>
    )
  }

  // Render for an individual component/machine
  if (machineId) {
    const m = mlMetrics.machines[machineId]
    if (!m) {
      return (
        <div className="flex items-center justify-center py-20 text-xs text-slate-300 font-mono h-full">
          No metrics data available for component '{machineId}'.
        </div>
      )
    }

    const total = m.total_samples
    const tpPct = total > 0 ? (m.tp / total * 100).toFixed(1) : '0'
    const tnPct = total > 0 ? (m.tn / total * 100).toFixed(1) : '0'
    const fpPct = total > 0 ? (m.fp / total * 100).toFixed(1) : '0'
    const fnPct = total > 0 ? (m.fn / total * 100).toFixed(1) : '0'

    return (
      <div className="flex flex-col gap-6">
        <div>
          <span className="text-[11px] font-mono font-bold text-[#c58af9] uppercase tracking-wide">COMPONENT ML METRICS</span>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mt-3">
            {[
              { label: 'Accuracy', value: m.accuracy, color: '#81c995' },
              { label: 'Precision', value: m.precision, color: '#8ab4f8' },
              { label: 'Recall', value: m.recall, color: '#fdd663' },
              { label: 'F1-Score', value: m.f1, color: '#c58af9' },
            ].map(({ label, value, color }) => (
              <div key={label} className="bg-[#0d0f20] border border-white/5 rounded-2xl p-4 flex flex-col items-center gap-2">
                <span className="text-[11px] font-mono font-bold text-slate-300 uppercase tracking-wide">{label}</span>
                <span className="text-3xl font-black font-mono" style={{ color }}>
                  {value > 0 ? `${value}%` : '—'}
                </span>
              </div>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-4 mt-3 text-[11px] font-mono text-slate-300">
            <span>Total Samples: <strong className="text-white">{total.toLocaleString()}</strong></span>
            <span>TP: <strong className="text-[#81c995]">{m.tp.toLocaleString()}</strong></span>
            <span>TN: <strong className="text-[#8ab4f8]">{m.tn.toLocaleString()}</strong></span>
            <span>FP: <strong className="text-[#fdd663]">{m.fp.toLocaleString()}</strong></span>
            <span>FN: <strong className="text-[#ee675c]">{m.fn.toLocaleString()}</strong></span>
          </div>
        </div>

        <div className="bg-[#0d0f20] border border-white/5 rounded-2xl p-4 md:p-5 flex flex-col gap-4">
          <span className="text-[11px] font-mono font-bold text-[#c58af9] uppercase tracking-wide font-mono">CONFUSION MATRIX</span>
          
          <div className="flex flex-col sm:flex-row gap-4">
            <div className="flex-1">
              {/* Column Headers */}
              <div className="grid grid-cols-[60px_1fr_1fr] gap-1 mb-1">
                <div />
                <span className="text-[11px] font-mono font-bold text-center text-slate-300 uppercase">Pred. Anomaly</span>
                <span className="text-[11px] font-mono font-bold text-center text-slate-300 uppercase">Pred. Normal</span>
              </div>
              {/* Row 1: Actual Anomaly */}
              <div className="grid grid-cols-[60px_1fr_1fr] gap-1 mb-1">
                <div className="flex items-center">
                  <span className="text-[11px] font-mono font-bold text-slate-300 uppercase leading-tight">Actual Anomaly</span>
                </div>
                <div className="bg-[#81c995]/10 border border-[#81c995]/20 rounded-xl p-2 text-center">
                  <span className="text-sm md:text-lg font-black font-mono text-[#81c995]">{m.tp.toLocaleString()}</span>
                  <span className="block text-[11px] font-mono text-[#81c995]/70 mt-0.5">TP ({tpPct}%)</span>
                </div>
                <div className="bg-[#ee675c]/10 border border-[#ee675c]/20 rounded-xl p-2 text-center">
                  <span className="text-sm md:text-lg font-black font-mono text-[#ee675c]">{m.fn.toLocaleString()}</span>
                  <span className="block text-[11px] font-mono text-[#ee675c]/70 mt-0.5">FN ({fnPct}%)</span>
                </div>
              </div>
              {/* Row 2: Actual Normal */}
              <div className="grid grid-cols-[60px_1fr_1fr] gap-1">
                <div className="flex items-center">
                  <span className="text-[11px] font-mono font-bold text-slate-300 uppercase leading-tight">Actual Normal</span>
                </div>
                <div className="bg-[#fdd663]/10 border border-[#fdd663]/20 rounded-xl p-2 text-center">
                  <span className="text-sm md:text-lg font-black font-mono text-[#fdd663]">{m.fp.toLocaleString()}</span>
                  <span className="block text-[11px] font-mono text-[#fdd663]/70 mt-0.5">FP ({fpPct}%)</span>
                </div>
                <div className="bg-[#8ab4f8]/10 border border-[#8ab4f8]/20 rounded-xl p-2 text-center">
                  <span className="text-sm md:text-lg font-black font-mono text-[#8ab4f8]">{m.tn.toLocaleString()}</span>
                  <span className="block text-[11px] font-mono text-[#8ab4f8]/70 mt-0.5">TN ({tnPct}%)</span>
                </div>
              </div>
            </div>

            {/* Metric Bars */}
            <div className="w-full sm:w-[130px] flex flex-col justify-center gap-2 shrink-0">
              {[
                { label: 'ACC', value: m.accuracy, color: '#81c995' },
                { label: 'PRC', value: m.precision, color: '#8ab4f8' },
                { label: 'RCL', value: m.recall, color: '#fdd663' },
                { label: 'F1',  value: m.f1, color: '#c58af9' },
              ].map(({ label, value, color }) => (
                <div key={label} className="flex flex-col gap-0.5">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-mono font-bold text-slate-300">{label}</span>
                    <span className="text-[11px] font-mono font-bold" style={{ color }}>{value > 0 ? `${value}%` : '—'}</span>
                  </div>
                  <div className="w-full h-1.5 bg-white/5 rounded-full overflow-hidden">
                    <div 
                      className="h-full rounded-full transition-all duration-500"
                      style={{ width: `${Math.min(value, 100)}%`, backgroundColor: color }}
                    />
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>

        {/* Legend */}
        <div className="flex flex-wrap items-center justify-center gap-6 text-[11px] font-mono text-slate-300 pt-2 border-t border-white/5">
          <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-sm bg-[#81c995]"></span> True Positive</span>
          <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-sm bg-[#8ab4f8]"></span> True Negative</span>
          <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-sm bg-[#fdd663]"></span> False Positive</span>
          <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-sm bg-[#ee675c]"></span> False Negative</span>
        </div>
      </div>
    )
  }

  // Fallback / Original Aggregate view
  return (
    <div className="flex flex-col gap-8">
      {/* Aggregate Overview Cards */}
      <div>
        <span className="text-[11px] font-mono font-bold text-[#c58af9] uppercase tracking-wide">AGGREGATE FLEET PERFORMANCE</span>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mt-3">
          {[
            { label: 'Accuracy', value: mlMetrics.aggregate.accuracy, color: '#81c995' },
            { label: 'Precision', value: mlMetrics.aggregate.precision, color: '#8ab4f8' },
            { label: 'Recall', value: mlMetrics.aggregate.recall, color: '#fdd663' },
            { label: 'F1-Score', value: mlMetrics.aggregate.f1, color: '#c58af9' },
          ].map(({ label, value, color }) => (
            <div key={label} className="bg-[#0d0f20] border border-white/5 rounded-2xl p-4 flex flex-col items-center gap-2">
              <span className="text-[11px] font-mono font-bold text-slate-300 uppercase tracking-wide">{label}</span>
              <span className="text-3xl font-black font-mono" style={{ color }}>
                {value > 0 ? `${value}%` : '—'}
              </span>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-4 mt-3 text-[11px] font-mono text-slate-300">
          <span>Total Samples: <strong className="text-white">{mlMetrics.aggregate.total_samples.toLocaleString()}</strong></span>
          <span>TP: <strong className="text-[#81c995]">{mlMetrics.aggregate.tp.toLocaleString()}</strong></span>
          <span>TN: <strong className="text-[#8ab4f8]">{mlMetrics.aggregate.tn.toLocaleString()}</strong></span>
          <span>FP: <strong className="text-[#fdd663]">{mlMetrics.aggregate.fp.toLocaleString()}</strong></span>
          <span>FN: <strong className="text-[#ee675c]">{mlMetrics.aggregate.fn.toLocaleString()}</strong></span>
        </div>
      </div>

      {/* Per-Machine Confusion Matrices */}
      <div>
        <span className="text-[11px] font-mono font-bold text-[#c58af9] uppercase tracking-wide">PER-MACHINE CONFUSION MATRICES</span>
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-4 mt-3">
          {Object.entries(mlMetrics.machines).map(([mid, m]) => {
            const total = m.total_samples
            const tpPct = total > 0 ? (m.tp / total * 100).toFixed(1) : '0'
            const tnPct = total > 0 ? (m.tn / total * 100).toFixed(1) : '0'
            const fpPct = total > 0 ? (m.fp / total * 100).toFixed(1) : '0'
            const fnPct = total > 0 ? (m.fn / total * 100).toFixed(1) : '0'

            return (
              <div key={mid} className="bg-[#0d0f20] border border-white/5 rounded-2xl p-4 md:p-5 flex flex-col gap-4">
                {/* Machine Title */}
                <div className="flex items-center justify-between">
                  <div 
                    onClick={() => navigate(`/components/${mid}`)}
                    className="flex items-center gap-2 cursor-pointer group/title select-none"
                  >
                    <Cpu size={14} className="text-[#8ab4f8] group-hover/title:scale-110 transition-transform" />
                    <span className="text-xs font-bold text-white group-hover/title:text-[#8ab4f8] transition-colors">{mid.replace(/_/g, ' ').toUpperCase()}</span>
                  </div>
                  <span className="text-[11px] font-mono text-slate-300 bg-white/5 px-2 py-0.5 rounded-md border border-white/5">
                    {total.toLocaleString()} samples
                  </span>
                </div>

                {/* 2x2 Confusion Matrix Grid */}
                <div className="flex flex-col sm:flex-row gap-4">
                  <div className="flex-1">
                    {/* Column Headers */}
                    <div className="grid grid-cols-[60px_1fr_1fr] gap-1 mb-1">
                      <div />
                      <span className="text-[11px] font-mono font-bold text-center text-slate-300 uppercase">Pred. Anomaly</span>
                      <span className="text-[11px] font-mono font-bold text-center text-slate-300 uppercase">Pred. Normal</span>
                    </div>
                    {/* Row 1: Actual Anomaly */}
                    <div className="grid grid-cols-[60px_1fr_1fr] gap-1 mb-1">
                      <div className="flex items-center">
                        <span className="text-[11px] font-mono font-bold text-slate-300 uppercase leading-tight">Actual Anomaly</span>
                      </div>
                      <div className="bg-[#81c995]/10 border border-[#81c995]/20 rounded-xl p-2 text-center">
                        <span className="text-sm md:text-lg font-black font-mono text-[#81c995]">{m.tp.toLocaleString()}</span>
                        <span className="block text-[11px] font-mono text-[#81c995]/70 mt-0.5">TP ({tpPct}%)</span>
                      </div>
                      <div className="bg-[#ee675c]/10 border border-[#ee675c]/20 rounded-xl p-2 text-center">
                        <span className="text-sm md:text-lg font-black font-mono text-[#ee675c]">{m.fn.toLocaleString()}</span>
                        <span className="block text-[11px] font-mono text-[#ee675c]/70 mt-0.5">FN ({fnPct}%)</span>
                      </div>
                    </div>
                    {/* Row 2: Actual Normal */}
                    <div className="grid grid-cols-[60px_1fr_1fr] gap-1">
                      <div className="flex items-center">
                        <span className="text-[11px] font-mono font-bold text-slate-300 uppercase leading-tight">Actual Normal</span>
                      </div>
                      <div className="bg-[#fdd663]/10 border border-[#fdd663]/20 rounded-xl p-2 text-center">
                        <span className="text-sm md:text-lg font-black font-mono text-[#fdd663]">{m.fp.toLocaleString()}</span>
                        <span className="block text-[11px] font-mono text-[#fdd663]/70 mt-0.5">FP ({fpPct}%)</span>
                      </div>
                      <div className="bg-[#8ab4f8]/10 border border-[#8ab4f8]/20 rounded-xl p-2 text-center">
                        <span className="text-sm md:text-lg font-black font-mono text-[#8ab4f8]">{m.tn.toLocaleString()}</span>
                        <span className="block text-[11px] font-mono text-[#8ab4f8]/70 mt-0.5">TN ({tnPct}%)</span>
                      </div>
                    </div>
                  </div>

                  {/* Metric Bars */}
                  <div className="w-full sm:w-[130px] flex flex-col justify-center gap-2 shrink-0">
                    {[
                      { label: 'ACC', value: m.accuracy, color: '#81c995' },
                      { label: 'PRC', value: m.precision, color: '#8ab4f8' },
                      { label: 'RCL', value: m.recall, color: '#fdd663' },
                      { label: 'F1',  value: m.f1, color: '#c58af9' },
                    ].map(({ label, value, color }) => (
                      <div key={label} className="flex flex-col gap-0.5">
                        <div className="flex items-center justify-between">
                          <span className="text-[11px] font-mono font-bold text-slate-300">{label}</span>
                          <span className="text-[11px] font-mono font-bold" style={{ color }}>{value > 0 ? `${value}%` : '—'}</span>
                        </div>
                        <div className="w-full h-1.5 bg-white/5 rounded-full overflow-hidden">
                          <div 
                            className="h-full rounded-full transition-all duration-500"
                            style={{ width: `${Math.min(value, 100)}%`, backgroundColor: color }}
                          />
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            )
          })}
        </div>
      </div>

      {/* Legend */}
      <div className="flex flex-wrap items-center justify-center gap-6 text-[11px] font-mono text-slate-300 pt-2 border-t border-white/5">
        <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-sm bg-[#81c995]"></span> True Positive</span>
        <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-sm bg-[#8ab4f8]"></span> True Negative</span>
        <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-sm bg-[#fdd663]"></span> False Positive</span>
        <span className="flex items-center gap-1.5"><span className="w-2 h-2 rounded-sm bg-[#ee675c]"></span> False Negative</span>
      </div>
    </div>
  )
}
