/**
 * Categorical series colours for charts (dark surface), assigned to parts in a
 * fixed order so a part keeps its colour whatever is filtered. Validated with the
 * dataviz palette checker against the panel surface #070b14 (all checks pass;
 * worst adjacent CVD ΔE 10.1, normal-vision ΔE 21.1, contrast >= 3:1).
 * NAMUR status colours stay reserved for state, never for series identity.
 */
export const SERIES_COLORS = ['#338ced', '#e76624', '#00a888', '#d28e05', '#e24d8b', '#0aac23', '#9887ef', '#eb6263']

export const PART_ORDER = ['spindle', 'drive_motor', 'ball_screw', 'coolant', 'tool_holder', 'electrical_cabinet', 'bearing']

export function partColor(partId: string): string {
  const idx = PART_ORDER.indexOf(partId)
  if (idx >= 0) return SERIES_COLORS[idx % SERIES_COLORS.length]
  let h = 0
  for (const ch of partId) h = (h * 31 + ch.charCodeAt(0)) >>> 0
  return SERIES_COLORS[h % SERIES_COLORS.length]
}

export function partLabel(partId: string): string {
  return partId.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase())
}

/** Axis/tooltip inks — text never wears the series colour. */
export const CHART_INK = {
  axis: '#737373',
  grid: 'rgba(148, 163, 184, 0.12)',
  text: '#d4d4d4',
  muted: '#a3a3a3',
}
