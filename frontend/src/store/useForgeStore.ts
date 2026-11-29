import { create } from 'zustand'

interface ForgeState {
  selectedMachineId: string
  selectedPartId: string | null
  setSelectedMachineId: (id: string) => void
  setSelectedPartId: (id: string | null) => void
}

export const useForgeStore = create<ForgeState>((set) => ({
  selectedMachineId: 'cnc_mill_01',
  selectedPartId: 'spindle',
  setSelectedMachineId: (id) => set({ selectedMachineId: id }),
  setSelectedPartId: (id) => set({ selectedPartId: id }),
}))
