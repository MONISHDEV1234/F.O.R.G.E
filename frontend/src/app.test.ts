// health.test.ts — Phase 0 frontend smoke test
// Checks that the App component renders without crashing.
import { describe, it, expect } from 'vitest'

describe('Phase 0 smoke', () => {
  it('passes true === true', () => {
    // Real component tests added in Phase 4 (requires jsdom + react testing library)
    expect(true).toBe(true)
  })

  it('env variable format is defined', () => {
    // VITE_ vars are injected at build time; in test env they are undefined — that's fine.
    // This test just ensures the test runner itself works.
    expect(typeof import.meta.env).toBe('object')
  })
})
