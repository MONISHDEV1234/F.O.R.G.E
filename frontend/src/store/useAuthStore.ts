import { create } from 'zustand'

export type Role = 'operator' | 'engineer' | 'admin'

const ROLE_RANK: Record<Role, number> = { operator: 0, engineer: 1, admin: 2 }
const STORAGE_KEY = 'forge.auth'

interface StoredAuth {
  token: string
  username: string
  role: Role
}

interface AuthState {
  token: string | null
  username: string | null
  role: Role | null
  /** null until /api/auth/config has answered */
  authRequired: boolean | null
  setAuthRequired: (required: boolean) => void
  login: (auth: StoredAuth) => void
  logout: () => void
}

function readStored(): StoredAuth | null {
  if (typeof window === 'undefined') return null
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<StoredAuth>
    if (!parsed.token || !parsed.username || !parsed.role) return null
    return parsed as StoredAuth
  } catch {
    return null
  }
}

const stored = readStored()

export const useAuthStore = create<AuthState>((set) => ({
  token: stored?.token ?? null,
  username: stored?.username ?? null,
  role: stored?.role ?? null,
  authRequired: null,
  setAuthRequired: (required) => set({ authRequired: required }),
  login: (auth) => {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(auth))
    } catch {
      // storage unavailable (private mode): keep the session in memory only
    }
    set({ token: auth.token, username: auth.username, role: auth.role })
  },
  logout: () => {
    try {
      window.localStorage.removeItem(STORAGE_KEY)
    } catch {
      // ignore
    }
    set({ token: null, username: null, role: null })
  },
}))

/**
 * Whether the current session may use a feature that needs `min` role.
 * With authentication disabled on the backend everyone is effectively an admin.
 */
export function hasRole(state: Pick<AuthState, 'authRequired' | 'role'>, min: Role): boolean {
  if (state.authRequired === false) return true
  if (!state.role) return false
  return ROLE_RANK[state.role] >= ROLE_RANK[min]
}

export function useHasRole(min: Role): boolean {
  return useAuthStore((s) => hasRole(s, min))
}
