import { useEffect, useMemo, useRef, useState } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { ContactShadows, Environment, Grid, Lightformer, OrbitControls, RoundedBox } from '@react-three/drei'
import * as THREE from 'three'
import type { OrbitControls as OrbitControlsImpl } from 'three-stdlib'
import type { DataSourceKind, PartHealth } from '../types/forge'
import { FaultCallout3D, pickFaultPart } from './FaultCallout3D'
import {
  CENTER_ANCHORS,
  CENTER_CALLOUT_SCREEN,
  CENTER_CAMERAS,
  CENTER_DEFAULT_CAM,
  CENTER_DEFAULT_LOOK,
  MachiningCenterScene,
} from './MachiningCenter3D'
import { useForgeStore } from '../store/useForgeStore'

const DEFAULT_CAM_POS = new THREE.Vector3(2.1, 1.55, 2.35)
const DEFAULT_CAM_LOOK = new THREE.Vector3(0, 0.45, 0)

/** The 3D model follows the machine model the twin was created from. */
function variantFor(machineType: string | undefined): 'mill' | 'center' {
  return machineType === 'machining_center_5ax' ? 'center' : 'mill'
}

const SHORT_LABELS: Record<string, string> = {
  spindle: 'Spindle',
  drive_motor: 'Motor',
  ball_screw: 'Ball Screw',
  coolant: 'Coolant',
  tool_holder: 'Tool',
  electrical_cabinet: 'Cabinet',
}

const PART_ANCHORS: Record<string, [number, number, number]> = {
  spindle: [0, 0.85, 0.18],
  drive_motor: [-0.45, 0.58, 0.12],
  ball_screw: [0, 0.25, 0.35],
  coolant: [-0.55, 0.24, 0.12],
  tool_holder: [0.05, 0.46, 0.2],
  electrical_cabinet: [0.65, 0.54, 0.12],
}

declare global {
  interface Window {
    __forgeScene?: {
      machineId: string
      cameraDistance: number
      triangleCount?: number
      frameTimeMs?: number
      parts: Array<{ id: string; namur: string; risk: number; data_source: string }>
    }
  }
}

function CameraRig({
  variant,
  machineId,
  selectedPart,
  resetTick,
  parts,
  controlsRef,
  flyingRef,
  labelRefs,
}: {
  variant: 'mill' | 'center'
  machineId: string
  selectedPart: PartHealth | null
  resetTick: number
  parts: PartHealth[]
  controlsRef: React.RefObject<OrbitControlsImpl | null>
  flyingRef: React.MutableRefObject<boolean>
  labelRefs: React.MutableRefObject<Record<string, HTMLButtonElement | null>>
}) {
  const { camera, gl, size } = useThree()
  const defaultPos = variant === 'center' ? CENTER_DEFAULT_CAM : DEFAULT_CAM_POS
  const defaultLook = variant === 'center' ? CENTER_DEFAULT_LOOK : DEFAULT_CAM_LOOK
  const anchors = variant === 'center' ? CENTER_ANCHORS : PART_ANCHORS
  const targetPos = useRef(defaultPos.clone())
  const targetLook = useRef(defaultLook.clone())
  const projVec = useRef(new THREE.Vector3())

  useEffect(() => {
    const pos = selectedPart?.camera?.pos
    const look = selectedPart?.camera?.look
    if (pos && pos.length === 3) {
      targetPos.current.set(pos[0] * 1.35, pos[1] * 1.25, pos[2] * 1.35)
    } else {
      targetPos.current.copy(defaultPos)
    }
    if (look && look.length === 3) {
      targetLook.current.set(look[0], look[1], look[2])
    } else {
      targetLook.current.copy(defaultLook)
    }
    flyingRef.current = true
    // Fly only when the selected part (or reset) changes: camera arrays are re-created on
    // every SSE frame, so depending on them would restart the animation 4x per second.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedPart?.part_id, resetTick, flyingRef, variant])

  useFrame((_, delta) => {
    if (flyingRef.current) {
      const alpha = Math.min(1, delta * 4.5)
      camera.position.lerp(targetPos.current, alpha)
      if (controlsRef.current) {
        controlsRef.current.target.lerp(targetLook.current, alpha)
        controlsRef.current.update()
      }
      if (camera.position.distanceTo(targetPos.current) < 0.03) {
        flyingRef.current = false
      }
    }

    const lookPt = controlsRef.current?.target ?? defaultLook
    window.__forgeScene = {
      machineId,
      cameraDistance: Number(camera.position.distanceTo(lookPt).toFixed(4)),
      triangleCount: gl.info.render.triangles,
      frameTimeMs: Number((delta * 1000).toFixed(2)),
      parts: parts.map((p) => ({
        id: p.part_id,
        namur: p.namur_code,
        risk: p.risk_ema,
        data_source: p.data_source,
      })),
    }

    // Project 3D anchors to 2D screen coords with simple collision avoidance (no <Html> portal)
    const projected: Array<{ id: string; x: number; y: number; visible: boolean }> = []
    for (const p of parts) {
      const anchor = anchors[p.part_id] ?? [0, 0.5, 0]
      projVec.current.set(anchor[0], anchor[1], anchor[2]).project(camera)
      const visible = projVec.current.z < 1
      const rawX = (projVec.current.x * 0.5 + 0.5) * size.width
      const rawY = (-projVec.current.y * 0.5 + 0.5) * size.height
      const x = Math.min(Math.max(rawX, 75), Math.max(75, size.width - 75))
      const y = Math.min(Math.max(rawY, 52), Math.max(52, size.height - 46))
      projected.push({ id: p.part_id, x, y, visible })
    }
    projected.sort((a, b) => a.y - b.y)
    for (let i = 0; i < projected.length; i++) {
      for (let j = 0; j < i; j++) {
        const prev = projected[j]
        const cur = projected[i]
        if (Math.abs(cur.x - prev.x) < 130 && Math.abs(cur.y - prev.y) < 28) {
          cur.y = Math.min(prev.y + 28, Math.max(52, size.height - 46))
        }
      }
    }
    for (const item of projected) {
      const el = labelRefs.current[item.id]
      if (el) {
        el.style.opacity = item.visible ? '1' : '0'
        el.style.transform = `translate3d(${item.x.toFixed(1)}px, ${item.y.toFixed(1)}px, 0) translate(-50%, -50%)`
      }
    }
  })

  return null
}

/** Instanced helper for repeated cylindrical/box details (ball-screw threads, motor fins, cabinet vents). */
function InstancedDetails({
  count,
  geometry,
  material,
  transforms,
}: {
  count: number
  geometry: THREE.BufferGeometry
  material: THREE.Material
  transforms: Array<{ pos: [number, number, number]; rot?: [number, number, number] }>
}) {
  const ref = useRef<THREE.InstancedMesh>(null)
  useEffect(() => {
    if (!ref.current) return
    const dummy = new THREE.Object3D()
    transforms.forEach((t, i) => {
      dummy.position.set(...t.pos)
      if (t.rot) dummy.rotation.set(...t.rot)
      else dummy.rotation.set(0, 0, 0)
      dummy.updateMatrix()
      ref.current!.setMatrixAt(i, dummy.matrix)
    })
    ref.current.instanceMatrix.needsUpdate = true
  }, [transforms])

  return <instancedMesh ref={ref} args={[geometry, material, count]} castShadow />
}

/** Stepped LatheGeometry profile for spindle housing & tool holder. */
function useLatheProfile(points: Array<[number, number]>, segments = 20) {
  return useMemo(() => {
    const pts = points.map(([r, y]) => new THREE.Vector2(r, y))
    return new THREE.LatheGeometry(pts, segments)
  }, [points, segments])
}

function usePartEmissive(part: PartHealth | undefined, selected: boolean, hovered: boolean) {
  const matRef = useRef<THREE.MeshStandardMaterial>(null)
  const color = part && part.namur_code !== 'N' && part.namur_code !== 'C' ? part.namur_color : '#8a8a8a'
  useFrame(({ clock }) => {
    if (!matRef.current || !part) return
    if (part.namur_code === 'F' || part.namur_code === 'O') {
      const pulse = 0.5 + 0.5 * Math.sin(clock.getElapsedTime() * 6.0)
      matRef.current.emissiveIntensity = 0.25 + 0.75 * pulse
    } else {
      matRef.current.emissiveIntensity = selected ? 0.4 : hovered ? 0.28 : 0.14
    }
  })
  return { matRef, color }
}

function SpindleAssembly({
  part,
  selected,
  onSelect,
  onHover,
}: {
  part: PartHealth
  selected: boolean
  onSelect: (id: string) => void
  onHover: (p: PartHealth | null) => void
}) {
  const [hovered, setHovered] = useState(false)
  const { matRef, color } = usePartEmissive(part, selected, hovered)
  const shaftRef = useRef<THREE.Group>(null)
  const headRef = useRef<THREE.Group>(null)

  const housingGeo = useLatheProfile([
    [0.08, -0.22],
    [0.14, -0.22],
    [0.14, -0.08],
    [0.19, -0.05],
    [0.19, 0.18],
    [0.16, 0.2],
    [0.16, 0.28],
    [0.0, 0.28],
  ])

  useFrame(({ clock }, delta) => {
    const t = clock.getElapsedTime()
    if (shaftRef.current) {
      const speed = part.namur_code === 'F' ? 6.0 : part.namur_code === 'O' ? 9.0 : 14.0
      shaftRef.current.rotation.y += delta * speed
    }
    if (headRef.current) {
      const plunge = -0.02 + Math.sin(t * 1.1) * 0.018
      const jitter =
        part.namur_code === 'F' || part.namur_code === 'O'
          ? Math.sin(t * 48.0) * 0.005
          : 0
      headRef.current.position.y = 0.78 + plunge
      headRef.current.position.x = jitter
    }
  })

  return (
    <group
      ref={headRef}
      name={part.mesh}
      position={[0, 0.78, 0.15]}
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
      <mesh geometry={housingGeo} castShadow receiveShadow>
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false}
          ref={matRef}
          color="#4a4a4a"
          emissive={color}
          emissiveIntensity={0.18}
          roughness={0.32}
          metalness={0.65}
        />
      </mesh>
      {/* Z-axis saddle carriage bolting spindle onto column guideways */}
      <RoundedBox position={[0, 0.08, -0.17]} args={[0.36, 0.34, 0.22]} radius={0.02} smoothness={2} castShadow receiveShadow>
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#383838" roughness={0.48} metalness={0.55} />
      </RoundedBox>
      <group ref={shaftRef}>
        <mesh position={[0, -0.24, 0]} castShadow>
          <cylinderGeometry args={[0.07, 0.07, 0.08, 18]} />
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#b0b0b0" metalness={0.85} roughness={0.2} />
        </mesh>
      </group>
      {selected && (
        <mesh raycast={() => null}>
          <cylinderGeometry args={[0.21, 0.21, 0.54, 16]} />
          <meshBasicMaterial color="#e8e8e8" wireframe />
        </mesh>
      )}
    </group>
  )
}

function ToolHolderAssembly({
  part,
  selected,
  onSelect,
  onHover,
}: {
  part: PartHealth
  selected: boolean
  onSelect: (id: string) => void
  onHover: (p: PartHealth | null) => void
}) {
  const [hovered, setHovered] = useState(false)
  const { matRef, color } = usePartEmissive(part, selected, hovered)
  const spinRef = useRef<THREE.Group>(null)
  const holderGroupRef = useRef<THREE.Group>(null)

  const holderGeo = useLatheProfile([
    [0.028, -0.06],
    [0.055, -0.04],
    [0.055, 0.02],
    [0.072, 0.04],
    [0.072, 0.09],
    [0.045, 0.12],
    [0.0, 0.12],
  ])

  useFrame(({ clock }, delta) => {
    const t = clock.getElapsedTime()
    if (spinRef.current) spinRef.current.rotation.y += delta * 15.0
    if (holderGroupRef.current) {
      const plunge = -0.02 + Math.sin(t * 1.1) * 0.018
      const chatter =
        part.namur_code === 'F' || part.namur_code === 'O'
          ? Math.sin(t * 52.0) * 0.004
          : 0
      holderGroupRef.current.position.y = 0.42 + plunge
      holderGroupRef.current.position.x = chatter
    }
  })

  return (
    <group
      ref={holderGroupRef}
      name={part.mesh}
      position={[0, 0.42, 0.15]}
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
      <group ref={spinRef}>
        <mesh geometry={holderGeo} castShadow>
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false}
            ref={matRef}
            color="#666666"
            emissive={color}
            emissiveIntensity={0.18}
            metalness={0.8}
            roughness={0.25}
          />
        </mesh>
        {/* End mill shank + 4 helical flute ribs */}
        <mesh position={[0, -0.13, 0]} castShadow>
          <cylinderGeometry args={[0.022, 0.022, 0.14, 12]} />
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#cfcfcf" metalness={0.9} roughness={0.18} />
        </mesh>
        {[0, 1, 2, 3].map((idx) => (
          <mesh
            key={idx}
            position={[0, -0.15, 0]}
            rotation={[0.18, (idx * Math.PI) / 2, 0.12]}
          >
            <boxGeometry args={[0.048, 0.1, 0.007]} />
            <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#7c7c7c" metalness={0.85} roughness={0.22} />
          </mesh>
        ))}
      </group>
      {selected && (
        <mesh raycast={() => null} position={[0, -0.04, 0]}>
          <cylinderGeometry args={[0.09, 0.09, 0.34, 12]} />
          <meshBasicMaterial color="#e8e8e8" wireframe />
        </mesh>
      )}
    </group>
  )
}

function BallScrewAndTableAssembly({
  part,
  selected,
  onSelect,
  onHover,
}: {
  part: PartHealth
  selected: boolean
  onSelect: (id: string) => void
  onHover: (p: PartHealth | null) => void
}) {
  const [hovered, setHovered] = useState(false)
  const { matRef, color } = usePartEmissive(part, selected, hovered)
  const tableRef = useRef<THREE.Group>(null)
  const screwRef = useRef<THREE.Mesh>(null)

  const threadGeo = useMemo(() => new THREE.TorusGeometry(0.032, 0.008, 8, 16), [])
  const steelMat = useMemo(
    () => new THREE.MeshPhysicalMaterial({ transparent: true, opacity: 0.62, clearcoat: 1, depthWrite: false, color: '#b0b0b0', metalness: 0.85, roughness: 0.25 }),
    [],
  )
  const threadTransforms = useMemo(
    () =>
      Array.from({ length: 24 }, (_, i) => ({
        pos: [-0.46 + i * 0.04, 0.03, 0.15] as [number, number, number],
        rot: [0, Math.PI / 2, 0] as [number, number, number],
      })),
    [],
  )

  useFrame(({ clock }, delta) => {
    const t = clock.getElapsedTime()
    if (tableRef.current) {
      tableRef.current.position.x = Math.sin(t * 0.85) * 0.15
      tableRef.current.position.z = 0.15 + Math.cos(t * 0.425) * 0.025
    }
    if (screwRef.current) {
      screwRef.current.rotation.y += Math.cos(t * 0.85) * delta * 8.0
    }
  })

  return (
    <group
      name={part.mesh}
      position={[0, 0.05, 0]}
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
      {/* Linear guide rails */}
      {[-0.02, 0.32].map((zPos, i) => (
        <mesh key={i} position={[0, 0.02, zPos]} castShadow>
          <boxGeometry args={[1.18, 0.03, 0.04]} />
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#7c7c7c" metalness={0.85} roughness={0.22} />
        </mesh>
      ))}
      {/* Ball screw shaft + instanced threads + bearing blocks */}
      <group position={[0, 0.03, 0.15]} rotation={[0, 0, Math.PI / 2]}>
        <mesh ref={screwRef} castShadow>
          <cylinderGeometry args={[0.024, 0.024, 1.04, 14]} />
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#b0b0b0" metalness={0.88} roughness={0.2} />
        </mesh>
      </group>
      <InstancedDetails count={24} geometry={threadGeo} material={steelMat} transforms={threadTransforms} />
      {[-0.54, 0.54].map((xPos, i) => (
        <mesh key={i} position={[xPos, 0.035, 0.15]} castShadow>
          <boxGeometry args={[0.06, 0.08, 0.12]} />
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#383838" metalness={0.5} roughness={0.4} />
        </mesh>
      ))}

      {/* Moving worktable + T-slots + vise/workpiece */}
      <group ref={tableRef} position={[0, 0.085, 0.15]}>
        <RoundedBox args={[0.88, 0.07, 0.44]} radius={0.012} smoothness={3} castShadow receiveShadow>
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false}
            ref={matRef}
            color="#4a4a4a"
            emissive={color}
            emissiveIntensity={0.14}
            metalness={0.6}
            roughness={0.35}
          />
        </RoundedBox>
        {[-0.12, 0, 0.12].map((zOff, i) => (
          <mesh key={i} position={[0, 0.037, zOff]}>
            <boxGeometry args={[0.84, 0.006, 0.018]} />
            <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#161616" roughness={0.8} />
          </mesh>
        ))}
        {/* Vise jaws + aluminum billet + milled pocket */}
        <mesh position={[0, 0.06, 0]} castShadow>
          <boxGeometry args={[0.26, 0.045, 0.22]} />
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#262626" metalness={0.55} roughness={0.4} />
        </mesh>
        <mesh position={[0, 0.095, -0.08]} castShadow>
          <boxGeometry args={[0.22, 0.035, 0.035]} />
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#4a4a4a" metalness={0.7} roughness={0.3} />
        </mesh>
        <mesh position={[0, 0.095, 0.08]} castShadow>
          <boxGeometry args={[0.22, 0.035, 0.035]} />
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#4a4a4a" metalness={0.7} roughness={0.3} />
        </mesh>
        {/* Brushed aluminum workpiece billet */}
        <mesh position={[0, 0.108, 0]} castShadow receiveShadow>
          <boxGeometry args={[0.18, 0.045, 0.12]} />
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#cfcfcf" metalness={0.88} roughness={0.22} />
        </mesh>
        {/* Machined pocket recess */}
        <mesh position={[0, 0.131, 0]}>
          <boxGeometry args={[0.13, 0.004, 0.075]} />
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#383838" metalness={0.75} roughness={0.35} />
        </mesh>
      </group>

      {selected && (
        <mesh raycast={() => null} position={[0, 0.09, 0.15]}>
          <boxGeometry args={[1.22, 0.24, 0.5]} />
          <meshBasicMaterial color="#e8e8e8" wireframe />
        </mesh>
      )}
    </group>
  )
}

function DriveMotorAssembly({
  part,
  selected,
  onSelect,
  onHover,
}: {
  part: PartHealth
  selected: boolean
  onSelect: (id: string) => void
  onHover: (p: PartHealth | null) => void
}) {
  const [hovered, setHovered] = useState(false)
  const { matRef, color } = usePartEmissive(part, selected, hovered)
  const fanRef = useRef<THREE.Group>(null)
  const motorGroupRef = useRef<THREE.Group>(null)

  const finGeo = useMemo(() => new THREE.CylinderGeometry(0.185, 0.185, 0.012, 20), [])
  const finMat = useMemo(
    () => new THREE.MeshPhysicalMaterial({ transparent: true, opacity: 0.62, clearcoat: 1, depthWrite: false, color: '#383838', metalness: 0.65, roughness: 0.35 }),
    [],
  )
  const finTransforms = useMemo(
    () => Array.from({ length: 12 }, (_, i) => ({ pos: [0, -0.14 + i * 0.026, 0] as [number, number, number] })),
    [],
  )

  useFrame(({ clock }, delta) => {
    const t = clock.getElapsedTime()
    if (fanRef.current) {
      fanRef.current.rotation.y += delta * 14.0
    }
    if (motorGroupRef.current) {
      const wobble =
        part.namur_code === 'F' || part.namur_code === 'O'
          ? Math.sin(t * 42.0) * 0.005
          : 0
      motorGroupRef.current.position.x = -0.58 + wobble
    }
  })

  return (
    <group
      ref={motorGroupRef}
      name={part.mesh}
      position={[-0.58, 0.56, -0.22]}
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
      <mesh castShadow receiveShadow>
        <cylinderGeometry args={[0.16, 0.16, 0.38, 22]} />
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false}
          ref={matRef}
          color="#383838"
          emissive={color}
          emissiveIntensity={0.16}
          metalness={0.55}
          roughness={0.4}
        />
      </mesh>
      <InstancedDetails count={12} geometry={finGeo} material={finMat} transforms={finTransforms} />
      {/* Top fan end-cap + spinning cooling rotor */}
      <mesh position={[0, 0.21, 0]} castShadow>
        <cylinderGeometry args={[0.15, 0.16, 0.06, 20]} />
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#262626" metalness={0.5} roughness={0.5} />
      </mesh>
      {/* Lower mounting flange & bracket bolting motor to machine column */}
      <mesh position={[0.21, -0.18, -0.02]} castShadow receiveShadow>
        <boxGeometry args={[0.42, 0.07, 0.24]} />
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#383838" metalness={0.6} roughness={0.4} />
      </mesh>
      {/* Belt-drive guard connecting motor pulley to spindle head casting */}
      <mesh position={[0.24, 0.34, 0.08]} rotation={[0, -0.25, 0.38]} castShadow>
        <boxGeometry args={[0.56, 0.09, 0.18]} />
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#262626" metalness={0.55} roughness={0.45} />
      </mesh>
      <group ref={fanRef} position={[0, 0.245, 0]}>
        {[0, 1, 2].map((b) => (
          <mesh key={b} rotation={[0, (b * Math.PI) / 3, 0]}>
            <boxGeometry args={[0.24, 0.01, 0.025]} />
            <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#d4d4d4" metalness={0.7} roughness={0.25} />
          </mesh>
        ))}
      </group>
      {selected && (
        <mesh raycast={() => null}>
          <cylinderGeometry args={[0.21, 0.21, 0.48, 16]} />
          <meshBasicMaterial color="#e8e8e8" wireframe />
        </mesh>
      )}
    </group>
  )
}

function CoolantAssembly({
  part,
  selected,
  onSelect,
  onHover,
}: {
  part: PartHealth
  selected: boolean
  onSelect: (id: string) => void
  onHover: (p: PartHealth | null) => void
}) {
  const [hovered, setHovered] = useState(false)
  const { matRef, color } = usePartEmissive(part, selected, hovered)

  const hoseGeo = useMemo(() => {
    const curve = new THREE.CatmullRomCurve3([
      new THREE.Vector3(0.05, 0.19, 0),
      new THREE.Vector3(0.22, 0.42, 0.05),
      new THREE.Vector3(0.48, 0.38, -0.05),
      new THREE.Vector3(0.6, 0.24, -0.08),
    ])
    return new THREE.TubeGeometry(curve, 16, 0.018, 8, false)
  }, [])

  return (
    <group
      name={part.mesh}
      position={[-0.72, 0.18, 0.24]}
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
      <RoundedBox args={[0.34, 0.34, 0.34]} radius={0.025} smoothness={3} castShadow receiveShadow>
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false}
          ref={matRef}
          color="#1a1a1a"
          emissive={color}
          emissiveIntensity={0.14}
          metalness={0.35}
          roughness={0.5}
        />
      </RoundedBox>
      {/* Pump cap */}
      <mesh position={[0.05, 0.19, 0]} castShadow>
        <cylinderGeometry args={[0.06, 0.06, 0.06, 14]} />
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#4a4a4a" metalness={0.6} roughness={0.35} />
      </mesh>
      {/* Coolant hose + brass nozzle */}
      <mesh geometry={hoseGeo} castShadow>
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#3a3a3a" roughness={0.45} metalness={0.2} />
      </mesh>
      <mesh position={[0.6, 0.23, -0.08]} rotation={[0, 0, -0.7]}>
        <coneGeometry args={[0.02, 0.05, 10]} />
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#3346c4" metalness={0.8} roughness={0.25} />
      </mesh>
      {selected && (
        <mesh raycast={() => null}>
          <boxGeometry args={[0.4, 0.4, 0.4]} />
          <meshBasicMaterial color="#e8e8e8" wireframe />
        </mesh>
      )}
    </group>
  )
}

function CabinetAssembly({
  part,
  worstNamur,
  selected,
  onSelect,
  onHover,
}: {
  part: PartHealth
  worstNamur: string
  selected: boolean
  onSelect: (id: string) => void
  onHover: (p: PartHealth | null) => void
}) {
  const [hovered, setHovered] = useState(false)
  const { matRef, color } = usePartEmissive(part, selected, hovered)

  const ventGeo = useMemo(() => new THREE.BoxGeometry(0.22, 0.012, 0.015), [])
  const ventMat = useMemo(() => new THREE.MeshPhysicalMaterial({ transparent: true, opacity: 0.62, clearcoat: 1, depthWrite: false, color: '#161616', roughness: 0.7 }), [])
  const ventTransforms = useMemo(
    () => Array.from({ length: 8 }, (_, i) => ({ pos: [0, -0.26 + i * 0.032, 0.228] as [number, number, number] })),
    [],
  )

  return (
    <group
      name={part.mesh}
      position={[0.78, 0.48, -0.18]}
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
      <RoundedBox args={[0.42, 0.86, 0.44]} radius={0.02} smoothness={3} castShadow receiveShadow>
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false}
          ref={matRef}
          color="#383838"
          emissive={color}
          emissiveIntensity={0.14}
          metalness={0.5}
          roughness={0.42}
        />
      </RoundedBox>
      {/* Door handle */}
      <mesh position={[0.14, 0.04, 0.23]}>
        <boxGeometry args={[0.025, 0.14, 0.025]} />
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#b0b0b0" metalness={0.8} roughness={0.25} />
      </mesh>
      {/* Instanced vents */}
      <InstancedDetails count={8} geometry={ventGeo} material={ventMat} transforms={ventTransforms} />
      {/* Emissive indicator lights + E-stop */}
      {[
        [-0.1, 0.34, '#ec4899'],
        [-0.03, 0.34, '#3346c4'],
        [0.04, 0.34, part.namur_code === 'F' ? '#ef4444' : '#4a4a4a'],
      ].map(([x, y, c], idx) => (
        <mesh key={idx} position={[x as number, y as number, 0.228]}>
          <sphereGeometry args={[0.016, 10, 10]} />
          <meshStandardMaterial color={c as string} emissive={c as string} emissiveIntensity={1.6} />
        </mesh>
      ))}
      {/* Red E-stop mushroom button */}
      <mesh position={[0.12, 0.34, 0.235]} rotation={[Math.PI / 2, 0, 0]}>
        <cylinderGeometry args={[0.022, 0.018, 0.02, 12]} />
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#dc2626" roughness={0.35} />
      </mesh>
      {/* 3-Tier Industrial Stack Light on cabinet roof */}
      <mesh position={[0, 0.48, 0]}>
        <cylinderGeometry args={[0.012, 0.012, 0.12, 10]} />
        <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#7c7c7c" metalness={0.8} roughness={0.25} />
      </mesh>
      {[
        { y: 0.56, col: '#ec4899', active: worstNamur === 'N' },
        { y: 0.61, col: '#3346c4', active: worstNamur === 'M' },
        { y: 0.66, col: '#ef4444', active: worstNamur === 'O' || worstNamur === 'F' },
      ].map((tier, idx) => (
        <mesh key={idx} position={[0, tier.y, 0]}>
          <cylinderGeometry args={[0.032, 0.032, 0.045, 14]} />
          <meshStandardMaterial
            color={tier.active ? tier.col : '#262626'}
            emissive={tier.active ? tier.col : '#000000'}
            emissiveIntensity={tier.active ? 2.2 : 0}
            roughness={0.25}
          />
        </mesh>
      ))}
      {selected && (
        <mesh raycast={() => null}>
          <boxGeometry args={[0.48, 0.92, 0.5]} />
          <meshBasicMaterial color="#e8e8e8" wireframe />
        </mesh>
      )}
    </group>
  )
}

function HousingEnclosure({ transparent }: { transparent: boolean }) {
  const noopRaycast = () => null
  return (
    <group name="housing_panels">
      {/* Dark glass front window */}
      <mesh position={[0, 0.58, 0.66]} raycast={noopRaycast}>
        <boxGeometry args={[1.65, 0.96, 0.025]} />
        <meshPhysicalMaterial
          color="#161616"
          transparent
          opacity={transparent ? 0.08 : 0.36}
          roughness={0.12}
          metalness={0.2}
          depthWrite={false}
        />
      </mesh>
      {/* Metallic window frame bars */}
      {[
        [0, 1.07, 0.66, 1.72, 0.05, 0.05],
        [0, 0.09, 0.66, 1.72, 0.05, 0.05],
        [-0.84, 0.58, 0.66, 0.05, 1.02, 0.05],
        [0.84, 0.58, 0.66, 0.05, 1.02, 0.05],
      ].map(([x, y, z, w, h, d], i) => (
        <mesh key={i} position={[x, y, z]} raycast={noopRaycast}>
          <boxGeometry args={[w, h, d]} />
          <meshStandardMaterial
            color="#4a4a4a"
            transparent
            opacity={transparent ? 0.2 : 0.85}
            metalness={0.6}
            roughness={0.35}
          />
        </mesh>
      ))}
    </group>
  )
}

/** Dynamic coolant spray stream at the tool-workpiece contact zone (shuts off on coolant fault). */
function MachiningEffects({ parts }: { parts: PartHealth[] }) {
  const coolantJetRef = useRef<THREE.Mesh>(null)
  const coolantPart = parts.find((p) => p.part_id === 'coolant')
  const coolantHealthy = coolantPart ? coolantPart.namur_code !== 'O' && coolantPart.namur_code !== 'F' : true

  useFrame(({ clock }) => {
    const t = clock.getElapsedTime()
    if (coolantJetRef.current) {
      coolantJetRef.current.visible = coolantHealthy
      if (coolantHealthy) {
        const mat = coolantJetRef.current.material as THREE.MeshBasicMaterial
        mat.opacity = 0.28 + 0.12 * Math.sin(t * 14.0)
      }
    }
  })

  return (
    <group>
      {/* Coolant stream from nozzle (-0.12, 0.41, 0.16) to cut (0, 0.27, 0.15) */}
      <mesh
        ref={coolantJetRef}
        position={[-0.06, 0.34, 0.155]}
        rotation={[0, 0, -0.72]}
        raycast={() => null}
      >
        <cylinderGeometry args={[0.006, 0.022, 0.19, 8]} />
        <meshBasicMaterial color="#d4d4d4" transparent opacity={0.35} depthWrite={false} />
      </mesh>
    </group>
  )
}

export function MachineTwin3D({
  machineId,
  machineType,
  parts,
  selectedPartId,
  dataSource,
  activePreset,
  autoFocus = true,
  autoFocusPaused = false,
  onToggleAutoFocus,
  onSelectPart,
}: {
  machineId: string
  machineType?: string
  parts: PartHealth[]
  selectedPartId: string | null
  dataSource: DataSourceKind
  activePreset?: string | null
  autoFocus?: boolean
  autoFocusPaused?: boolean
  onToggleAutoFocus?: () => void
  onSelectPart: (id: string | null) => void
}) {
  const [interiorOpen, setInteriorOpen] = useState(false)
  const [hoveredPart, setHoveredPart] = useState<PartHealth | null>(null)
  const [resetTick, setResetTick] = useState(0)
  const variant = variantFor(machineType)
  const lowGraphics = useForgeStore((s) => s.lowGraphics)
  const setLowGraphics = useForgeStore((s) => s.setLowGraphics)
  const controlsRef = useRef<OrbitControlsImpl | null>(null)
  const flyingRef = useRef(false)
  const labelRefs = useRef<Record<string, HTMLButtonElement | null>>({})
  const rawSelected = parts.find((p) => p.part_id === selectedPartId) ?? null
  const selectedPart =
    rawSelected && variant === 'center' && CENTER_CAMERAS[rawSelected.part_id]
      ? { ...rawSelected, camera: CENTER_CAMERAS[rawSelected.part_id] }
      : rawSelected
  const faultCallout = pickFaultPart(parts, selectedPartId)
  const isTransparent = interiorOpen || selectedPart !== null

  const byId = Object.fromEntries(parts.map((p) => [p.part_id, p]))
  const select = (id: string) => {
    setInteriorOpen(true)
    onSelectPart(id)
  }

  return (
    <div
      data-testid="twin-canvas-container"
      className="relative h-[420px] xl:h-[500px] w-full overflow-hidden rounded-lg border border-sky-500/30 bg-[#050505] shadow-[0_0_25px_rgba(14,165,233,0.12)]"
    >
      <div className="pointer-events-none absolute top-0 left-0 z-10 h-3.5 w-3.5 border-t-2 border-l-2 border-sky-400/70" />
      <div className="pointer-events-none absolute top-0 right-0 z-10 h-3.5 w-3.5 border-t-2 border-r-2 border-sky-400/70" />
      <div className="pointer-events-none absolute bottom-0 left-0 z-10 h-3.5 w-3.5 border-b-2 border-l-2 border-sky-400/70" />
      <div className="pointer-events-none absolute bottom-0 right-0 z-10 h-3.5 w-3.5 border-b-2 border-r-2 border-sky-400/70" />
      <Canvas
        shadows={!lowGraphics}
        dpr={lowGraphics ? 1 : [1, 2]}
        camera={{ position: [2.1, 1.55, 2.35], fov: 42 }}
        onPointerMissed={() => {
          setInteriorOpen(false)
          onSelectPart(null)
          setResetTick((t) => t + 1)
        }}
        onClick={() => setInteriorOpen(true)}
      >
        <color attach="background" args={['#050505']} />
        <ambientLight intensity={1.0} />
        <directionalLight position={[3.5, 5.5, 3.5]} intensity={1.9} color="#ffffff" castShadow shadow-mapSize={[1024, 1024]} />
        <hemisphereLight args={['#d4d4d4', '#050505', 0.35]} />

        {/* Offline procedural environment map (zero remote HDR fetches) */}
        <Environment resolution={128}>
          <Lightformer intensity={3.2} position={[0, 4, 2]} scale={[6, 2, 1]} color="#ffffff" />
          <Lightformer intensity={2.6} position={[-4, 2, -2]} scale={[4, 3, 1]} color="#a3a3a3" />
          <Lightformer intensity={2.4} position={[4, 1.5, -2]} scale={[4, 3, 1]} color="#e8e8e8" />
        </Environment>

        {variant === 'center' ? (
          <MachiningCenterScene parts={parts} selectedPartId={selectedPartId} onSelect={select} onHover={setHoveredPart} />
        ) : (
          <>
        {/* Cast VMC base, column & head casting (chamfered RoundedBox) */}
        <RoundedBox position={[0, -0.04, 0]} args={[2.1, 0.14, 1.32]} radius={0.025} smoothness={3} receiveShadow>
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#262626" roughness={0.65} metalness={0.45} />
        </RoundedBox>
        <RoundedBox position={[0, 0.62, -0.26]} args={[0.48, 1.24, 0.36]} radius={0.03} smoothness={3} castShadow receiveShadow>
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#383838" roughness={0.55} metalness={0.5} />
        </RoundedBox>
        <RoundedBox position={[0, 1.04, -0.02]} args={[0.44, 0.24, 0.56]} radius={0.03} smoothness={3} castShadow receiveShadow>
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#383838" roughness={0.5} metalness={0.55} />
        </RoundedBox>
        {/* Z-axis column linear guideways + enclosure worklight */}
        {[-0.13, 0.13].map((xPos, i) => (
          <mesh key={i} position={[xPos, 0.68, -0.075]} castShadow>
            <boxGeometry args={[0.032, 0.88, 0.028]} />
            <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#7c7c7c" metalness={0.88} roughness={0.2} />
          </mesh>
        ))}
        {/* Armored cable tray connecting electrical cabinet to column */}
        <mesh position={[0.42, 0.8, -0.22]} rotation={[0, 0, 0.22]} castShadow>
          <boxGeometry args={[0.42, 0.06, 0.08]} />
          <meshPhysicalMaterial transparent opacity={0.62} clearcoat={1} clearcoatRoughness={0.08} envMapIntensity={1.6} depthWrite={false} color="#262626" metalness={0.65} roughness={0.4} />
        </mesh>
        <pointLight position={[0, 0.82, 0.28]} intensity={0.85} distance={2.2} color="#ffffff" />

        <HousingEnclosure transparent={isTransparent} />
        {!lowGraphics && <MachiningEffects parts={parts} />}

        {byId.spindle && (
          <SpindleAssembly
            part={byId.spindle}
            selected={selectedPartId === 'spindle'}
            onSelect={select}
            onHover={setHoveredPart}
          />
        )}
        {byId.tool_holder && (
          <ToolHolderAssembly
            part={byId.tool_holder}
            selected={selectedPartId === 'tool_holder'}
            onSelect={select}
            onHover={setHoveredPart}
          />
        )}
        {byId.ball_screw && (
          <BallScrewAndTableAssembly
            part={byId.ball_screw}
            selected={selectedPartId === 'ball_screw'}
            onSelect={select}
            onHover={setHoveredPart}
          />
        )}
        {byId.drive_motor && (
          <DriveMotorAssembly
            part={byId.drive_motor}
            selected={selectedPartId === 'drive_motor'}
            onSelect={select}
            onHover={setHoveredPart}
          />
        )}
        {byId.coolant && (
          <CoolantAssembly
            part={byId.coolant}
            selected={selectedPartId === 'coolant'}
            onSelect={select}
            onHover={setHoveredPart}
          />
        )}
        {byId.electrical_cabinet && (
          <CabinetAssembly
            part={byId.electrical_cabinet}
            worstNamur={
              parts.some((p) => p.namur_code === 'F')
                ? 'F'
                : parts.some((p) => p.namur_code === 'O')
                  ? 'O'
                  : parts.some((p) => p.namur_code === 'M')
                    ? 'M'
                    : 'N'
            }
            selected={selectedPartId === 'electrical_cabinet'}
            onSelect={select}
            onHover={setHoveredPart}
          />
        )}

          </>
        )}

        {faultCallout && <FaultCallout3D
            part={faultCallout.part}
            others={faultCallout.others}
            onSelect={select}
            anchors={variant === 'center' ? CENTER_ANCHORS : undefined}
            screen={variant === 'center' ? CENTER_CALLOUT_SCREEN : undefined}
          />}

        <CameraRig
          variant={variant}
          machineId={machineId}
          selectedPart={selectedPart}
          resetTick={resetTick}
          parts={parts}
          controlsRef={controlsRef}
          flyingRef={flyingRef}
          labelRefs={labelRefs}
        />

        <Grid
          position={[0, -0.112, 0]}
          args={[10, 10]}
          cellSize={0.5}
          cellThickness={0.5}
          cellColor="#1c1c1c"
          sectionSize={2}
          sectionThickness={1}
          sectionColor="#3a3a3a"
          fadeDistance={9}
        />
        {!lowGraphics && <ContactShadows position={[0, -0.108, 0]} opacity={0.5} scale={5} blur={2} />}
        <OrbitControls
          ref={controlsRef}
          makeDefault
          enableZoom
          enablePan
          enableRotate
          zoomSpeed={1.0}
          minDistance={0.9}
          maxDistance={6.0}
          maxPolarAngle={Math.PI / 2 - 0.05}
          onStart={() => {
            flyingRef.current = false
          }}
        />
      </Canvas>

      {/* Projected non-overlapping floating labels (safe DOM overlay, no <Html> portal) */}
      <div className="pointer-events-none absolute inset-0 overflow-hidden">
        {parts.map((p) => {
          const isFaulty = p.namur_code === 'F' || p.namur_code === 'O'
          const isSel = selectedPartId === p.part_id
          return (
            <button
              key={p.part_id}
              ref={(el) => {
                labelRefs.current[p.part_id] = el
              }}
              type="button"
              data-testid={`twin-label-${p.part_id}`}
              onClick={(e) => {
                e.stopPropagation()
                select(p.part_id)
              }}
              style={{ opacity: 0, left: 0, top: 0 }}
              className={`pointer-events-auto absolute flex items-center gap-1 rounded-full border px-1.5 py-[1px] text-[9px] font-medium shadow-sm backdrop-blur-sm transition-colors ${
                isSel
                  ? 'border-sky-400 bg-slate-950/90 text-sky-100'
                  : isFaulty
                    ? 'border-red-500/80 bg-slate-950/90 text-red-100'
                    : 'border-slate-700/70 bg-slate-950/70 text-slate-200 hover:border-slate-500'
              }`}
            >
              <span className="relative flex h-1.5 w-1.5">
                {isFaulty && (
                  <span
                    className="absolute inline-flex h-full w-full animate-ping rounded-full opacity-75"
                    style={{ backgroundColor: p.namur_color }}
                  />
                )}
                <span
                  className="relative inline-flex h-1.5 w-1.5 rounded-full"
                  style={{ backgroundColor: p.namur_color }}
                />
              </span>
              <span className="whitespace-nowrap">{SHORT_LABELS[p.part_id] ?? p.label}</span>
              <span className="font-mono text-[9px] text-slate-300">
                {p.namur_code}·{p.risk_ema.toFixed(0)}
              </span>
            </button>
          )
        })}
      </div>

      {/* Top-left HUD */}
      <div className="pointer-events-none absolute top-3 left-3 flex flex-col gap-1 rounded border border-slate-800/90 bg-slate-950/85 px-2.5 py-1.5 text-[11px] backdrop-blur-sm">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-slate-200">
            {activePreset ? `Scenario: ${activePreset}` : 'Live Telemetry'}
          </span>
          <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] text-cyan-300">
            {dataSource === 'replay' ? 'real replay' : dataSource === 'simulated' ? 'SIMULATED' : dataSource}
          </span>
        </div>
      </div>

      {(hoveredPart || selectedPart) && (
        <div className="pointer-events-none absolute bottom-11 left-3 rounded border border-cyan-500/40 bg-slate-950/90 px-2.5 py-1 text-xs text-slate-100">
          {(hoveredPart ?? selectedPart)?.label} · NAMUR {(hoveredPart ?? selectedPart)?.namur_code} · Risk{' '}
          {(hoveredPart ?? selectedPart)?.risk_ema.toFixed(1)}
        </div>
      )}

      <div className="pointer-events-none absolute bottom-3 left-3 rounded border border-slate-800 bg-slate-950/80 px-2.5 py-1 text-[11px] text-slate-400">
        Scroll to zoom · Drag to orbit · Right-drag to pan · Click part to inspect
      </div>

      <div className="absolute top-3 right-3 flex items-center gap-1.5">
        <span
          data-testid="model-label"
          className="rounded border border-slate-700 bg-slate-900/90 px-2 py-1 text-[11px] font-medium text-slate-300"
        >
          {variant === 'center' ? '5-Axis Machining Center' : 'Compact CNC Mill'}
        </span>
        <button
          type="button"
          data-testid="low-graphics-toggle"
          onClick={() => setLowGraphics(!lowGraphics)}
          className={`rounded border px-2 py-1 text-[11px] font-medium transition ${
            lowGraphics
              ? 'border-amber-500/60 bg-amber-500/15 text-amber-200'
              : 'border-slate-700 bg-slate-900/90 text-slate-300 hover:border-sky-400'
          }`}
        >
          Low graphics: {lowGraphics ? 'ON' : 'OFF'}
        </button>
        {onToggleAutoFocus && (
          <button
            type="button"
            data-testid="auto-focus-toggle"
            onClick={onToggleAutoFocus}
            className={`rounded border px-2.5 py-1 text-xs font-medium transition ${
              autoFocus && !autoFocusPaused
                ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-200 hover:bg-cyan-500/25'
                : 'border-amber-500/50 bg-amber-500/15 text-amber-200 hover:bg-amber-500/25'
            }`}
          >
            {autoFocusPaused ? 'Resume auto' : `Auto-focus: ${autoFocus ? 'ON' : 'OFF'}`}
          </button>
        )}
        <button
          type="button"
          onClick={() => {
            setInteriorOpen(false)
            onSelectPart(null)
            setResetTick((t) => t + 1)
          }}
          className="rounded border border-slate-700 bg-slate-900/90 px-2.5 py-1 text-xs font-medium text-slate-200 hover:border-cyan-400"
        >
          Reset View
        </button>
      </div>
    </div>
  )
}
