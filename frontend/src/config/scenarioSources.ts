export type LiveScenarioBadge =
  | 'real recorded data (replay)'
  | 'published synthetic (AI4I 2020)'
  | 'SIMULATED'

export const OFFLINE_PLAYBACK_BANNER =
  'SIMULATED PLAYBACK — scripted, not live model output'

/**
 * Single source of truth mapping scenario IDs to their allowed live badge.
 * Offline-sim mode ALWAYS overrides this to OFFLINE_PLAYBACK_BANNER.
 */
export const SCENARIO_SOURCE_MAP: Record<string, LiveScenarioBadge> = {
  healthy: 'real recorded data (replay)',
  inner: 'real recorded data (replay)',
  outer: 'real recorded data (replay)',
  ball: 'real recorded data (replay)',
  unbalance: 'real recorded data (replay)',
  misalignment: 'real recorded data (replay)',
  tool_wear: 'published synthetic (AI4I 2020)',
  overheating: 'SIMULATED',
  electrical_overload: 'SIMULATED',
  coolant_loss: 'SIMULATED',
}

export function getScenarioBadge(
  scenarioId: string,
  offlineSimMode: boolean,
  backendDataSource?: string,
): string {
  if (offlineSimMode) {
    return OFFLINE_PLAYBACK_BANNER
  }
  if (backendDataSource === 'real replay') return 'real recorded data (replay)'
  if (backendDataSource === 'published synthetic') return 'published synthetic (AI4I 2020)'
  if (backendDataSource === 'simulated') return 'SIMULATED'
  return SCENARIO_SOURCE_MAP[scenarioId] ?? 'SIMULATED'
}
