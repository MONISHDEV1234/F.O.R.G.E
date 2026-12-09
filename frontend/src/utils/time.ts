/** "3 min ago" style relative time for unix-seconds timestamps. */
export function timeAgo(tsSeconds: number, now: number = Date.now()): string {
  const diff = Math.max(0, now / 1000 - tsSeconds)
  if (diff < 45) return 'just now'
  if (diff < 90) return '1 min ago'
  if (diff < 3600) return `${Math.round(diff / 60)} min ago`
  if (diff < 5400) return '1 h ago'
  if (diff < 86400) return `${Math.round(diff / 3600)} h ago`
  const days = Math.round(diff / 86400)
  return days === 1 ? 'yesterday' : `${days} days ago`
}

export function formatDateTime(tsSeconds: number): string {
  return new Date(tsSeconds * 1000).toLocaleString([], {
    month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  })
}

/** Human duration between two unix-second timestamps. */
export function formatDuration(seconds: number): string {
  const s = Math.max(0, Math.round(seconds))
  if (s < 60) return `${s} s`
  if (s < 3600) return `${Math.floor(s / 60)} min ${s % 60 ? `${s % 60} s` : ''}`.trim()
  const h = Math.floor(s / 3600)
  const m = Math.round((s % 3600) / 60)
  return m ? `${h} h ${m} min` : `${h} h`
}
