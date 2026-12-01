import { create } from 'zustand'

interface ForgeState {
  selectedMachineId: string
  selectedPartId: string | null
  autoFocus: boolean
  offlineSimMode: boolean
  lowGraphics: boolean
  setSelectedMachineId: (id: string) => void
  setSelectedPartId: (id: string | null) => void
  setAutoFocus: (enabled: boolean) => void
  setOfflineSimMode: (enabled: boolean) => void
  setLowGraphics: (enabled: boolean) => void
}

const initialOffline =
  typeof window !== 'undefined' &&
  new URLSearchParams(window.location.search).get('mode') === 'offline-sim'

export const useForgeStore = create<ForgeState>((set) => ({
  selectedMachineId: 'cnc_mill_01',
  selectedPartId: null,
  autoFocus: true,
  offlineSimMode: initialOffline,
  lowGraphics: false,
  setSelectedMachineId: (id) => set({ selectedMachineId: id }),
  setSelectedPartId: (id) => set({ selectedPartId: id }),
  setAutoFocus: (enabled) => set({ autoFocus: enabled }),
  setOfflineSimMode: (enabled) => set({ offlineSimMode: enabled }),
  setLowGraphics: (enabled) => set({ lowGraphics: enabled }),
}))
