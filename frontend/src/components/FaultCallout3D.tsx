import { useEffect, useMemo, useRef } from 'react'
import { useFrame } from '@react-three/fiber'
import { Billboard, Line } from '@react-three/drei'
import * as THREE from 'three'
import type { PartHealth } from '../types/forge'

/** Anchor points on the machine model where a part's leader line starts. */
const ANCHORS: Record<string, [number, number, number]> = {
  spindle: [0, 0.85, 0.18],
  drive_motor: [-0.45, 0.58, 0.12],
  ball_screw: [0, 0.25, 0.35],
  coolant: [-0.55, 0.24, 0.12],
  tool_holder: [0.05, 0.46, 0.2],
  electrical_cabinet: [0.65, 0.54, 0.12],
}

const SEVERITY: Record<string, number> = { F: 3, O: 2, M: 1 }
const SCREEN_X = 0.62
const SCREEN_Y = 1.05
const SCREEN_W = 0.52
const SCREEN_H = 0.26
const GLOW = '#fff6b3' // very light yellow

/** Pick the part to flag: the selected one if it has a problem, otherwise the worst. */
export function pickFaultPart(parts: PartHealth[], selectedId: string | null): { part: PartHealth; others: number } | null {
  const bad = parts.filter((p) => (SEVERITY[p.namur_code] ?? 0) > 0)
  if (bad.length === 0) return null
  const selected = bad.find((p) => p.part_id === selectedId)
  const worst = [...bad].sort((a, b) => SEVERITY[b.namur_code] - SEVERITY[a.namur_code] || b.risk_ema - a.risk_ema)[0]
  const part = selected ?? worst
  return { part, others: bad.length - 1 }
}

function drawScreen(name: string, status: string, risk: number, others: number): THREE.CanvasTexture {
  const c = document.createElement('canvas')
  c.width = 512
  c.height = 256
  const g = c.getContext('2d')
  if (g) {
    g.fillStyle = '#060606'
    g.fillRect(0, 0, 512, 256)
    // scanlines
    g.fillStyle = 'rgba(255,246,179,0.05)'
    for (let y = 0; y < 256; y += 4) g.fillRect(0, y, 512, 1)
    g.strokeStyle = GLOW
    g.lineWidth = 3
    g.strokeRect(8, 8, 496, 240)
    g.fillStyle = GLOW
    g.font = '600 22px "IBM Plex Mono", monospace'
    g.textAlign = 'center'
    g.fillText('⚠ FAULT DETECTED', 256, 52)
    g.shadowColor = GLOW
    g.shadowBlur = 18
    let size = 54
    g.font = `700 ${size}px "IBM Plex Mono", monospace`
    while (g.measureText(name.toUpperCase()).width > 460 && size > 22) {
      size -= 2
      g.font = `700 ${size}px "IBM Plex Mono", monospace`
    }
    g.fillText(name.toUpperCase(), 256, 138)
    g.shadowBlur = 0
    g.font = '500 22px "IBM Plex Mono", monospace'
    g.fillText(`${status} · RISK ${risk.toFixed(0)}`, 256, 190)
    if (others > 0) {
      g.font = '500 18px "IBM Plex Mono", monospace'
      g.fillStyle = 'rgba(255,246,179,0.7)'
      g.fillText(`+${others} more part${others === 1 ? '' : 's'} flagged`, 256, 222)
    }
  }
  const tex = new THREE.CanvasTexture(c)
  tex.colorSpace = THREE.SRGBColorSpace
  return tex
}

/**
 * In-scene fault callout: a leader line rises from the faulty part, bends along a slant,
 * runs straight, and ends at a small digital display whose text blinks in pale yellow.
 */
export function FaultCallout3D({
  part,
  others,
  onSelect,
  anchors = ANCHORS,
  screen = [SCREEN_X, SCREEN_Y],
}: {
  part: PartHealth
  others: number
  onSelect: (id: string) => void
  anchors?: Record<string, [number, number, number]>
  screen?: [number, number]
}) {
  const [screenX, screenY] = screen
  const matRef = useRef<THREE.MeshBasicMaterial>(null)
  const glowRef = useRef<THREE.MeshBasicMaterial>(null)
  const dotRef = useRef<THREE.MeshBasicMaterial>(null)
  const anchor = anchors[part.part_id] ?? [0, 0.5, 0.2]
  const [ax, ay, az] = anchor

  const points = useMemo<[number, number, number][]>(() => {
    const dir = ax <= screenX ? 1 : -1
    const edge = screenX - dir * (SCREEN_W / 2)
    const lift = Math.max(screenY - 0.16, ay + 0.15)
    return [
      [ax, ay, az], // on the part
      [ax, lift, az], // straight up
      [ax + dir * 0.12, screenY, az], // slant
      [edge, screenY, az], // straight run into the display
    ]
  }, [ax, ay, az, screenX, screenY])

  const tex = useMemo(
    () => drawScreen(part.label, part.namur_label, part.risk_ema, others),
    [part.label, part.namur_label, Math.round(part.risk_ema), others], // eslint-disable-line react-hooks/exhaustive-deps
  )
  useEffect(() => () => tex.dispose(), [tex])

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime()
    // soft blink ~1.1 Hz between dim and bright
    const k = 0.2 + 0.8 * (0.5 + 0.5 * Math.sin(t * Math.PI * 2.2))
    if (matRef.current) matRef.current.color.setScalar(k)
    if (glowRef.current) glowRef.current.opacity = 0.0 + 0.07 * k
    if (dotRef.current) dotRef.current.opacity = 0.35 + 0.65 * k
  })

  return (
    <group>
      <Line points={points} color={GLOW} lineWidth={2} transparent opacity={0.9} depthTest={false} renderOrder={20} />
      <mesh position={[ax, ay, az]} renderOrder={21}>
        <sphereGeometry args={[0.028, 16, 16]} />
        <meshBasicMaterial ref={dotRef} color={GLOW} transparent depthTest={false} toneMapped={false} />
      </mesh>
      <group position={[screenX, screenY, az]}>
        <Billboard follow>
          <group onClick={(e) => (e.stopPropagation(), onSelect(part.part_id))}>
            {/* bezel */}
            <mesh position={[0, 0, -0.012]}>
              <boxGeometry args={[SCREEN_W + 0.05, SCREEN_H + 0.05, 0.02]} />
              <meshStandardMaterial color="#141414" metalness={0.6} roughness={0.4} />
            </mesh>
            {/* glow halo */}
            <mesh position={[0, 0, -0.03]}>
              <planeGeometry args={[SCREEN_W + 0.1, SCREEN_H + 0.1]} />
              <meshBasicMaterial ref={glowRef} color={GLOW} transparent opacity={0.15} depthWrite={false} blending={THREE.AdditiveBlending} toneMapped={false} />
            </mesh>
            {/* display */}
            <mesh>
              <planeGeometry args={[SCREEN_W, SCREEN_H]} />
              <meshBasicMaterial ref={matRef} map={tex} toneMapped={false} />
            </mesh>
          </group>
        </Billboard>
      </group>
    </group>
  )
}
