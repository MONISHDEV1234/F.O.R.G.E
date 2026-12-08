import { describe, expect, it } from 'vitest'
import type { NamurCode, PartHealth } from './types/forge'
import { buildStatusHeadline } from './utils/headline'

const part = (label: string, code: NamurCode, risk: number) =>
  ({ part_id: label, label, namur_code: code, namur_label: code === 'F' ? 'Failure' : code, risk_ema: risk, attribution: null }) as unknown as PartHealth

describe('status headline', () => {
  it('shows an alarm even while the machine is still learning', () => {
    expect(buildStatusHeadline([part('Drive', 'C', 0), part('Spindle', 'F', 96)], 'collecting')).toContain('Spindle: Failure')
  })
  it('says it is learning when nothing is alarming', () => {
    expect(buildStatusHeadline([part('Drive', 'C', 0), part('Spindle', 'N', 9)], 'collecting')).toContain('Collecting')
  })
  it('says all normal once active', () => {
    expect(buildStatusHeadline([part('Spindle', 'N', 9)], 'active')).toBe('All components normal.')
  })
  it('does not call unscored parts normal', () => {
    const p = { ...part('Coolant', 'C', 0), operating_state: 'unlearned' } as PartHealth
    expect(buildStatusHeadline([p, part('Spindle', 'N', 5)], 'active')).toBe('New operating point: 1 of 2 components not scored until it is learned.')
  })
})
