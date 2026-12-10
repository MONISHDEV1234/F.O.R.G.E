import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useFrame } from '@react-three/fiber'
import { RoundedBox } from '@react-three/drei'
import * as THREE from 'three'
import type { PartHealth } from '../types/forge'

/**
 * Presentation model: a 5-axis gantry machining center. Same six monitored parts as the
 * standard mill so selection, status glow, labels and the fault callout all work unchanged.
 */

export const CENTER_ANCHORS: Record<string, [number, number, number]> = {
  spindle: [0, 0.62, 0.02],
  drive_motor: [1.36, 1.27, -0.35],
  ball_screw: [0, 0.2, 0.7],
  coolant: [0, 0.3, -0.62],
  tool_holder: [-1.0, 0.98, 0.22],
  electrical_cabinet: [1.72, 0.55, 0.15],
}

/** Camera per part, expressed so that MachineTwin3D's x1.35 / x1.25 scaling lands on the intended spot. */
export const CENTER_CAMERAS: Record<string, { pos: number[]; look: number[] }> = {
  spindle: { pos: [1.5, 1.05, 2.4], look: [0.1, 0.8, 0.05] },
  drive_motor: { pos: [2.2, 1.0, 1.1], look: [1.3, 1.27, -0.3] },
  ball_screw: { pos: [0.9, 0.4, 2.0], look: [0, 0.2, 0.6] },
  coolant: { pos: [0.8, 0.7, 0.4], look: [0, 0.3, -0.6] },
  tool_holder: { pos: [-1.1, 0.8, 1.7], look: [-1.0, 0.98, 0.2] },
  electrical_cabinet: { pos: [2.3, 0.85, 1.6], look: [1.7, 0.55, 0.1] },
}

export const CENTER_DEFAULT_CAM = new THREE.Vector3(2.9, 1.7, 3.3)
export const CENTER_DEFAULT_LOOK = new THREE.Vector3(0.3, 0.75, 0)
export const CENTER_CALLOUT_SCREEN: [number, number] = [0.75, 1.42]

interface PartProps {
  part: PartHealth
  selected: boolean
  onSelect: (id: string) => void
  onHover: (p: PartHealth | null) => void
}

function usePartGlow(part: PartHealth, selected: boolean, hovered: boolean) {
  const mat = useMemo(
    () =>
      new THREE.MeshPhysicalMaterial({
        color: '#7a7a7a',
        metalness: 0.6,
        roughness: 0.3,
        transparent: true,
        opacity: 0.85,
        clearcoat: 1,
        clearcoatRoughness: 0.08,
        envMapIntensity: 1.6,
        depthWrite: false,
        emissive: new THREE.Color('#8a8a8a'),
        emissiveIntensity: 0.1,
      }),
    [],
  )
  useEffect(() => () => mat.dispose(), [mat])
  const status = part.namur_code !== 'N' && part.namur_code !== 'C'
  useEffect(() => {
    mat.emissive.set(status ? part.namur_color : '#8a8a8a')
  }, [mat, status, part.namur_color])
  useFrame(({ clock }) => {
    if (part.namur_code === 'F' || part.namur_code === 'O') {
      mat.emissiveIntensity = 0.25 + 0.75 * (0.5 + 0.5 * Math.sin(clock.getElapsedTime() * 6))
    } else {
      mat.emissiveIntensity = selected ? 0.4 : hovered ? 0.28 : 0.1
    }
  })
  return mat
}

function PartGroup({
  part,
  selected,
  onSelect,
  onHover,
  children,
}: PartProps & { children: (mat: THREE.Material) => ReactNode }) {
  const [hovered, setHovered] = useState(false)
  const mat = usePartGlow(part, selected, hovered)
  return (
    <group
      name={part.mesh}
      onClick={(e) => {
        e.stopPropagation()
        onSelect(part.part_id)
      }}
      onPointerOver={(e) => {
        e.stopPropagation()
        setHovered(true)
        onHover(part)
        document.body.style.cursor = 'pointer'
      }}
      onPointerOut={() => {
        setHovered(false)
        onHover(null)
        document.body.style.cursor = 'auto'
      }}
    >
      {children(mat)}
    </group>
  )
}

function useMaterials() {
  return useMemo(() => {
    const glass = (color: string, opacity: number, metalness = 0.55, roughness = 0.3) =>
      new THREE.MeshPhysicalMaterial({
        color,
        metalness,
        roughness,
        transparent: true,
        opacity,
        clearcoat: 1,
        clearcoatRoughness: 0.1,
        envMapIntensity: 1.5,
        depthWrite: false,
      })
    return {
      casting: glass('#5c5c5c', 0.82),
      dark: glass('#262626', 0.9, 0.4, 0.5),
      steel: glass('#b8b8b8', 0.9, 0.95, 0.18),
      rail: glass('#d8d8d8', 0.95, 1, 0.12),
      panel: glass('#8a8a8a', 0.18, 0.3, 0.1),
      led: new THREE.MeshBasicMaterial({ color: '#f2f2f2', toneMapped: false }),
    }
  }, [])
}

type Mats = ReturnType<typeof useMaterials>

const noRaycast = () => null

function Structure({ m }: { m: Mats }) {
  return (
    <group name="structure">
      {/* heavy base casting + plinth */}
      <RoundedBox args={[2.75, 0.22, 1.62]} position={[0, -0.01, 0]} radius={0.03} smoothness={3} material={m.casting} receiveShadow />
      <RoundedBox args={[2.5, 0.05, 1.4]} position={[0, -0.14, 0]} radius={0.015} smoothness={2} material={m.dark} />
      {/* glowing base edge strip */}
      <mesh position={[0, -0.06, 0.82]} material={m.led}>
        <boxGeometry args={[2.4, 0.008, 0.008]} />
      </mesh>
      {/* twin columns */}
      {[-1.05, 1.05].map((x) => (
        <group key={x}>
          <RoundedBox args={[0.3, 1.3, 0.52]} position={[x, 0.75, -0.35]} radius={0.035} smoothness={3} material={m.casting} castShadow />
          <mesh position={[x, 0.75, -0.08]} material={m.dark}>
            <boxGeometry args={[0.2, 1.1, 0.02]} />
          </mesh>
          <mesh position={[x, 1.2, -0.06]} material={m.led}>
            <boxGeometry args={[0.014, 0.5, 0.006]} />
          </mesh>
        </group>
      ))}
      {/* gantry bridge */}
      <RoundedBox args={[2.45, 0.3, 0.5]} position={[0, 1.28, -0.35]} radius={0.04} smoothness={3} material={m.casting} castShadow />
      {[1.34, 1.2].map((y) => (
        <mesh key={y} position={[0, y, -0.08]} rotation={[0, 0, Math.PI / 2]} material={m.rail}>
          <cylinderGeometry args={[0.016, 0.016, 2.3, 16]} />
        </mesh>
      ))}
      {/* front glass guard */}
      <mesh position={[0, 0.58, 0.8]} material={m.panel} raycast={noRaycast}>
        <boxGeometry args={[2.3, 0.95, 0.02]} />
      </mesh>
      {[-1.15, 1.15].map((x) => (
        <mesh key={x} position={[x, 0.58, 0.8]} material={m.steel} raycast={noRaycast}>
          <boxGeometry args={[0.04, 0.99, 0.04]} />
        </mesh>
      ))}
      {/* cable chain along the gantry */}
      {Array.from({ length: 14 }, (_, i) => (
        <mesh key={i} position={[-0.55 + i * 0.085, 1.5, -0.35 + Math.sin(i * 0.5) * 0.02]} material={m.dark}>
          <boxGeometry args={[0.07, 0.06, 0.12]} />
        </mesh>
      ))}
    </group>
  )
}

function SpindleHead({ part, selected, onSelect, onHover }: PartProps) {
  const head = useRef<THREE.Group>(null)
  const tool = useRef<THREE.Group>(null)
  useFrame(({ clock }, delta) => {
    const t = clock.getElapsedTime()
    if (head.current) {
      head.current.position.x = Math.sin(t * 0.5) * 0.12
      head.current.position.y = part.namur_code === 'F' || part.namur_code === 'O' ? Math.sin(t * 50) * 0.004 : 0
      head.current.rotation.x = Math.sin(t * 0.35) * 0.22
    }
    if (tool.current) tool.current.rotation.y += delta * (part.namur_code === 'F' ? 7 : 14)
  })
  const profile = useMemo(
    () =>
      new THREE.LatheGeometry(
        (
          [
            [0.0, 0.25],
            [0.09, 0.25],
            [0.1, 0.18],
            [0.14, 0.14],
            [0.14, -0.12],
            [0.11, -0.16],
            [0.08, -0.24],
            [0.0, -0.24],
          ] as Array<[number, number]>
        ).map(([r, y]) => new THREE.Vector2(r, y)),
        28,
      ),
    [],
  )
  return (
    <group ref={head} position={[0, 0.7, 0.02]}>
      <PartGroup part={part} selected={selected} onSelect={onSelect} onHover={onHover}>
        {(mat) => (
          <group>
            {/* A-axis fork */}
            <RoundedBox args={[0.46, 0.14, 0.3]} position={[0, 0.3, 0]} radius={0.03} smoothness={3} material={mat} castShadow />
            <mesh position={[-0.2, 0.08, 0]} material={mat}>
              <boxGeometry args={[0.05, 0.4, 0.26]} />
            </mesh>
            <mesh position={[0.2, 0.08, 0]} material={mat}>
              <boxGeometry args={[0.05, 0.4, 0.26]} />
            </mesh>
            <mesh geometry={profile} material={mat} castShadow />
            <group ref={tool} position={[0, -0.27, 0]}>
              <mesh>
                <cylinderGeometry args={[0.02, 0.012, 0.18, 12]} />
                <meshStandardMaterial color="#e8e8e8" metalness={1} roughness={0.15} />
              </mesh>
              <mesh position={[0, -0.12, 0]}>
                <cylinderGeometry args={[0.03, 0.03, 0.05, 12]} />
                <meshStandardMaterial color="#9a9a9a" metalness={1} roughness={0.2} />
              </mesh>
            </group>
          </group>
        )}
      </PartGroup>
    </group>
  )
}

function ToolMagazine({ part, selected, onSelect, onHover }: PartProps) {
  const disc = useRef<THREE.Group>(null)
  useFrame((_, delta) => {
    if (disc.current) disc.current.rotation.z += delta * 0.35
  })
  return (
    <PartGroup part={part} selected={selected} onSelect={onSelect} onHover={onHover}>
      {(mat) => (
        <group position={[-1.0, 0.98, 0.22]}>
          <mesh position={[0, 0, -0.1]} rotation={[Math.PI / 2, 0, 0]} material={mat}>
            <cylinderGeometry args={[0.05, 0.05, 0.26, 16]} />
          </mesh>
          <group ref={disc}>
            <mesh rotation={[Math.PI / 2, 0, 0]} material={mat} castShadow>
              <cylinderGeometry args={[0.34, 0.34, 0.06, 48]} />
            </mesh>
            <mesh rotation={[Math.PI / 2, 0, 0]} position={[0, 0, 0.034]}>
              <cylinderGeometry args={[0.1, 0.1, 0.01, 32]} />
              <meshStandardMaterial color="#1a1a1a" metalness={0.8} roughness={0.3} />
            </mesh>
            {Array.from({ length: 12 }, (_, i) => {
              const a = (i / 12) * Math.PI * 2
              return (
                <group key={i} position={[Math.cos(a) * 0.3, Math.sin(a) * 0.3, 0.05]} rotation={[0, 0, a - Math.PI / 2]}>
                  <mesh rotation={[Math.PI / 2, 0, 0]}>
                    <cylinderGeometry args={[0.028, 0.028, 0.07, 12]} />
                    <meshStandardMaterial color="#d6d6d6" metalness={1} roughness={0.2} />
                  </mesh>
                  <mesh position={[0, 0.045, 0.03]}>
                    <cylinderGeometry args={[0.008, 0.008, 0.08, 8]} />
                    <meshStandardMaterial color="#9c9c9c" metalness={1} roughness={0.25} />
                  </mesh>
                </group>
              )
            })}
          </group>
        </group>
      )}
    </PartGroup>
  )
}

function TiltTable({ part, selected, onSelect, onHover }: PartProps) {
  const pallet = useRef<THREE.Group>(null)
  const screw = useRef<THREE.Group>(null)
  useFrame((_, delta) => {
    if (pallet.current) pallet.current.rotation.y += delta * 0.6
    if (screw.current) screw.current.rotation.x += delta * (part.namur_code === 'F' ? 2 : 5)
  })
  return (
    <>
      {/* rotary tilting trunnion table (structure, not a monitored part) */}
      <group position={[0, 0.2, 0.18]}>
        {[-0.56, 0.56].map((x) => (
          <RoundedBox key={x} args={[0.14, 0.42, 0.5]} position={[x, 0.08, 0]} radius={0.03} smoothness={3} castShadow>
            <meshPhysicalMaterial color="#666" metalness={0.6} roughness={0.3} transparent opacity={0.85} clearcoat={1} depthWrite={false} />
          </RoundedBox>
        ))}
        <group rotation={[-0.35, 0, 0]} position={[0, 0.16, 0]}>
          <mesh rotation={[0, 0, Math.PI / 2]}>
            <cylinderGeometry args={[0.07, 0.07, 1.0, 20]} />
            <meshStandardMaterial color="#9a9a9a" metalness={1} roughness={0.2} />
          </mesh>
          <group ref={pallet} position={[0, 0.07, 0]}>
            <mesh castShadow>
              <cylinderGeometry args={[0.44, 0.44, 0.07, 64]} />
              <meshPhysicalMaterial color="#c8c8c8" metalness={1} roughness={0.15} clearcoat={1} transparent opacity={0.92} />
            </mesh>
            {Array.from({ length: 8 }, (_, i) => (
              <mesh key={i} position={[0, 0.04, 0]} rotation={[0, (i * Math.PI) / 8, 0]}>
                <boxGeometry args={[0.86, 0.004, 0.018]} />
                <meshStandardMaterial color="#222" />
              </mesh>
            ))}
            {/* workpiece */}
            <RoundedBox args={[0.28, 0.2, 0.24]} position={[0, 0.14, 0]} radius={0.02} smoothness={2}>
              <meshPhysicalMaterial color="#e4e4e4" metalness={1} roughness={0.2} />
            </RoundedBox>
          </group>
        </group>
      </group>
      {/* ball-screw axis drive, front of base */}
      <PartGroup part={part} selected={selected} onSelect={onSelect} onHover={onHover}>
        {(mat) => (
          <group position={[0, 0.2, 0.7]}>
            <group ref={screw}>
              <mesh rotation={[0, 0, Math.PI / 2]} material={mat}>
                <cylinderGeometry args={[0.035, 0.035, 2.1, 20]} />
              </mesh>
              {Array.from({ length: 46 }, (_, i) => (
                <mesh key={i} position={[-1.0 + i * 0.0435, 0, 0]} rotation={[0, 0, Math.PI / 2]}>
                  <torusGeometry args={[0.037, 0.005, 6, 16]} />
                  <meshStandardMaterial color="#e0e0e0" metalness={1} roughness={0.2} />
                </mesh>
              ))}
            </group>
            {[-0.09, 0.09].map((y) => (
              <mesh key={y} position={[0, y, 0.03]} rotation={[0, 0, Math.PI / 2]}>
                <cylinderGeometry args={[0.012, 0.012, 2.1, 10]} />
                <meshStandardMaterial color="#f0f0f0" metalness={1} roughness={0.1} />
              </mesh>
            ))}
            {/* nut + bellows */}
            <mesh material={mat} position={[0.15, 0, 0]}>
              <boxGeometry args={[0.18, 0.14, 0.14]} />
            </mesh>
            {[-0.1, 0.4].map((x) => (
              <mesh key={x} position={[x, 0, 0]} rotation={[0, 0, Math.PI / 2]}>
                <cylinderGeometry args={[0.055, 0.055, 0.22, 16]} />
                <meshStandardMaterial color="#111" roughness={0.9} />
              </mesh>
            ))}
          </group>
        )}
      </PartGroup>
    </>
  )
}

function ServoMotor({ part, selected, onSelect, onHover }: PartProps) {
  const fan = useRef<THREE.Mesh>(null)
  useFrame((_, delta) => {
    if (fan.current) fan.current.rotation.y += delta * (part.namur_code === 'F' ? 4 : 12)
  })
  return (
    <PartGroup part={part} selected={selected} onSelect={onSelect} onHover={onHover}>
      {(mat) => (
        <group position={[1.36, 1.27, -0.35]} rotation={[0, 0, Math.PI / 2]}>
          <mesh material={mat} castShadow>
            <cylinderGeometry args={[0.15, 0.15, 0.42, 36]} />
          </mesh>
          {Array.from({ length: 9 }, (_, i) => (
            <mesh key={i} position={[0, (i - 4) * 0.042, 0]} material={mat}>
              <cylinderGeometry args={[0.168, 0.168, 0.018, 28]} />
            </mesh>
          ))}
          <mesh position={[0, -0.26, 0]} material={mat}>
            <cylinderGeometry args={[0.11, 0.11, 0.1, 24]} />
          </mesh>
          <mesh ref={fan} position={[0, 0.25, 0]}>
            <cylinderGeometry args={[0.1, 0.1, 0.03, 8]} />
            <meshStandardMaterial color="#555" metalness={0.8} roughness={0.3} />
          </mesh>
          <mesh position={[0.14, -0.1, 0.1]}>
            <boxGeometry args={[0.1, 0.12, 0.1]} />
            <meshStandardMaterial color="#222" metalness={0.5} roughness={0.5} />
          </mesh>
        </group>
      )}
    </PartGroup>
  )
}

function CoolantUnit({ part, selected, onSelect, onHover }: PartProps) {
  const hose = useMemo(() => {
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(0.3, 0.38, -0.62),
      new THREE.Vector3(0.45, 0.8, -0.5),
      new THREE.Vector3(0.28, 1.0, -0.15),
      new THREE.Vector3(0.1, 0.9, 0.0),
    ])
    return new THREE.TubeGeometry(curve, 40, 0.014, 8, false)
  }, [])
  return (
    <>
      <mesh geometry={hose}>
        <meshStandardMaterial color="#111" roughness={0.8} />
      </mesh>
      <PartGroup part={part} selected={selected} onSelect={onSelect} onHover={onHover}>
        {(mat) => (
          <group position={[0, 0.3, -0.62]}>
            <RoundedBox args={[0.85, 0.36, 0.32]} radius={0.03} smoothness={3} material={mat} castShadow />
            <mesh position={[0.28, 0.24, 0]} material={mat}>
              <cylinderGeometry args={[0.09, 0.09, 0.14, 24]} />
            </mesh>
            {[-0.3, -0.15, 0, 0.15].map((x) => (
              <mesh key={x} position={[x, 0.02, 0.165]}>
                <boxGeometry args={[0.07, 0.2, 0.01]} />
                <meshStandardMaterial color="#0a0a0a" />
              </mesh>
            ))}
            {/* sight-glass level indicator */}
            <mesh position={[-0.36, 0.04, 0.17]}>
              <cylinderGeometry args={[0.018, 0.018, 0.22, 12]} />
              <meshBasicMaterial color="#cfd8dc" transparent opacity={0.8} toneMapped={false} />
            </mesh>
          </group>
        )}
      </PartGroup>
      {/* nozzle ring around the cutting zone */}
      <mesh position={[0, 0.5, 0.02]} rotation={[Math.PI / 2, 0, 0]}>
        <torusGeometry args={[0.1, 0.008, 8, 24]} />
        <meshBasicMaterial color="#e0e0e0" toneMapped={false} />
      </mesh>
    </>
  )
}

function ControlCabinet({ part, worst, selected, onSelect, onHover }: PartProps & { worst: string }) {
  const lamp = useRef<THREE.MeshBasicMaterial>(null)
  const lampColor = worst === 'F' ? '#ef4444' : worst === 'O' ? '#f97316' : worst === 'M' ? '#3346c4' : '#ec4899'
  useFrame(({ clock }) => {
    if (lamp.current) lamp.current.opacity = worst === 'N' ? 0.9 : 0.4 + 0.6 * (0.5 + 0.5 * Math.sin(clock.getElapsedTime() * 6))
  })
  return (
    <PartGroup part={part} selected={selected} onSelect={onSelect} onHover={onHover}>
      {(mat) => (
        <group position={[1.72, 0.55, 0.15]}>
          <RoundedBox args={[0.52, 1.32, 0.78]} radius={0.035} smoothness={3} material={mat} castShadow />
          {/* louvre vents */}
          {Array.from({ length: 9 }, (_, i) => (
            <mesh key={i} position={[-0.265, -0.35 + i * 0.045, 0.1]}>
              <boxGeometry args={[0.012, 0.014, 0.4]} />
              <meshStandardMaterial color="#050505" />
            </mesh>
          ))}
          {/* HMI touch panel */}
          <mesh position={[-0.28, 0.25, -0.1]} rotation={[0, -Math.PI / 2, 0]}>
            <boxGeometry args={[0.32, 0.22, 0.02]} />
            <meshStandardMaterial color="#0c0c0c" metalness={0.5} roughness={0.3} />
          </mesh>
          <mesh position={[-0.292, 0.25, -0.1]} rotation={[0, -Math.PI / 2, 0]}>
            <planeGeometry args={[0.29, 0.19]} />
            <meshBasicMaterial color="#9fb3bd" toneMapped={false} />
          </mesh>
          {/* status tower light */}
          <group position={[0, 0.78, 0]}>
            <mesh>
              <cylinderGeometry args={[0.025, 0.025, 0.2, 12]} />
              <meshStandardMaterial color="#222" metalness={0.8} roughness={0.3} />
            </mesh>
            <mesh position={[0, 0.17, 0]}>
              <cylinderGeometry args={[0.05, 0.05, 0.1, 20]} />
              <meshBasicMaterial ref={lamp} color={lampColor} transparent toneMapped={false} />
            </mesh>
          </group>
        </group>
      )}
    </PartGroup>
  )
}

export function MachiningCenterScene({
  parts,
  selectedPartId,
  onSelect,
  onHover,
}: {
  parts: PartHealth[]
  selectedPartId: string | null
  onSelect: (id: string) => void
  onHover: (p: PartHealth | null) => void
}) {
  const m = useMaterials()
  const byId = Object.fromEntries(parts.map((p) => [p.part_id, p]))
  const worst = parts.some((p) => p.namur_code === 'F')
    ? 'F'
    : parts.some((p) => p.namur_code === 'O')
      ? 'O'
      : parts.some((p) => p.namur_code === 'M')
        ? 'M'
        : 'N'
  const common = (id: string) => ({ selected: selectedPartId === id, onSelect, onHover })
  return (
    <group>
      <pointLight position={[0.3, 2.2, 2.2]} intensity={3.2} distance={7} color="#ffffff" />
      <pointLight position={[-2, 1.2, 1.5]} intensity={1.6} distance={6} color="#dcdcdc" />
      <Structure m={m} />
      {byId.spindle && <SpindleHead part={byId.spindle} {...common('spindle')} />}
      {byId.tool_holder && <ToolMagazine part={byId.tool_holder} {...common('tool_holder')} />}
      {byId.ball_screw && <TiltTable part={byId.ball_screw} {...common('ball_screw')} />}
      {byId.drive_motor && <ServoMotor part={byId.drive_motor} {...common('drive_motor')} />}
      {byId.coolant && <CoolantUnit part={byId.coolant} {...common('coolant')} />}
      {byId.electrical_cabinet && <ControlCabinet part={byId.electrical_cabinet} worst={worst} {...common('electrical_cabinet')} />}
    </group>
  )
}
