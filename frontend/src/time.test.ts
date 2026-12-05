import { describe, expect, it } from 'vitest'
import { formatDuration, timeAgo } from './utils/time'

describe('time helpers', () => {
  const now = 1_800_000_000_000
  it('formats relative times', () => {
    expect(timeAgo(now / 1000 - 10, now)).toBe('just now')
    expect(timeAgo(now / 1000 - 600, now)).toBe('10 min ago')
    expect(timeAgo(now / 1000 - 7200, now)).toBe('2 h ago')
    expect(timeAgo(now / 1000 - 86400, now)).toBe('yesterday')
    expect(timeAgo(now / 1000 - 3 * 86400, now)).toBe('3 days ago')
    expect(timeAgo(now / 1000 + 50, now)).toBe('just now')
  })
  it('formats durations', () => {
    expect(formatDuration(42)).toBe('42 s')
    expect(formatDuration(120)).toBe('2 min')
    expect(formatDuration(125)).toBe('2 min 5 s')
    expect(formatDuration(3600)).toBe('1 h')
    expect(formatDuration(5400)).toBe('1 h 30 min')
  })
})
