import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiFetch, fetchMachines, streamUrl } from './api/client'
import { hasRole, useAuthStore } from './store/useAuthStore'

afterEach(() => {
  useAuthStore.getState().logout()
  useAuthStore.getState().setAuthRequired(false)
  vi.restoreAllMocks()
})

describe('role checks', () => {
  it('treats everyone as admin when auth is disabled', () => {
    expect(hasRole({ authRequired: false, role: null }, 'admin')).toBe(true)
  })

  it('ranks operator < engineer < admin when auth is required', () => {
    expect(hasRole({ authRequired: true, role: 'operator' }, 'engineer')).toBe(false)
    expect(hasRole({ authRequired: true, role: 'engineer' }, 'engineer')).toBe(true)
    expect(hasRole({ authRequired: true, role: 'admin' }, 'engineer')).toBe(true)
    expect(hasRole({ authRequired: true, role: null }, 'operator')).toBe(false)
  })
})

describe('authenticated API client', () => {
  it('sends the Bearer token when logged in', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{"machines":[]}', { status: 200 }))
    useAuthStore.getState().login({ token: 'tok-123', username: 'eng', role: 'engineer' })
    await fetchMachines()
    const headers = new Headers(fetchMock.mock.calls[0][1]?.headers)
    expect(headers.get('Authorization')).toBe('Bearer tok-123')
  })

  it('sends no Authorization header when logged out', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{}', { status: 200 }))
    await apiFetch('/api/machines')
    const headers = new Headers(fetchMock.mock.calls[0][1]?.headers)
    expect(headers.has('Authorization')).toBe(false)
  })

  it('drops the session on 401 so the login screen comes back', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{"detail":"Invalid or expired Bearer token"}', { status: 401 }))
    useAuthStore.getState().login({ token: 'expired', username: 'op', role: 'operator' })
    await expect(fetchMachines()).rejects.toThrow(/401/)
    expect(useAuthStore.getState().token).toBeNull()
  })

  it('surfaces the backend error detail', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response('{"detail":"Requires role \'engineer\'"}', { status: 403 }))
    await expect(fetchMachines()).rejects.toThrow(/Requires role 'engineer'/)
  })

  it('puts the token in the SSE URL because EventSource cannot send headers', () => {
    expect(streamUrl('/api/stream/m1')).toBe('/api/stream/m1')
    useAuthStore.getState().login({ token: 'a b', username: 'op', role: 'operator' })
    expect(streamUrl('/api/stream/m1')).toBe('/api/stream/m1?access_token=a%20b')
  })
})
