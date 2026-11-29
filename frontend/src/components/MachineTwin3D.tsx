import { useEffect, useRef, useState } from 'react'
import { Canvas, useFrame, useThree } from '@react-three/fiber'
import { ContactShadows, OrbitControls } from '@react-three/drei'
import * as THREE from 'three'
import type { OrbitControls as OrbitControlsImpl } from 'three-stdlib'
import type { DataSourceKind, PartHealth } from '../types/forge'

interface PartGeometrySpec {
  position: [number, number, number]
  size: [number, number, number]
  shape: 'cylinder' | 'box'
}

const PART_LAYOUT: Record<string, PartGeometrySpec> = {
  spindle: { position: [0, 0.78, 0.15], size: [0.22, 0.55, 0.22], shape: 'cylinder' },
  tool_holder: { position: [0, 0.36, 0.15], size: [0.1, 0.26, 0.1], shape: 'cylinder' },
  ball_screw: { position: [0, 0.08, 0.15], size: [1.3, 0.14, 0.65], shape: 'box' },
  drive_motor: { position: [-0.62, 0.55, -0.25], size: [0.24, 0.44, 0.24], shape: 'cylinder' },
  coolant: { position: [-0.72, 0.22, 0.25], size: [0.36, 0.38, 0.36], shape: 'box' },
  electrical_cabinet: { position: [0.76, 0.52, -0.22], size: [0.42, 0.85, 0.44], shape: 'box' },
  bearing: { position: [0, 0.45, 0], size: [0.42, 0.24, 0.42], shape: 'cylinder' },
}

const DEFAULT_CAM_POS = new THREE.Vector3(1.9, 1.5, 2.2)
const DEFAULT_CAM_LOOK = new THREE.Vector3(0, 0.45, 0)

declare global {
  interface Window {
    __forgeScene?: {
      machineId: string
      cameraDistance: number
      parts: Array<{ id: string; namur: string; risk: number; data_source: string }>
    }
  }
}

function CameraRig({
  machineId,
  selectedPart,
  resetTick,
  parts,
  controlsRef,
  flyingRef,
}: {
  machineId: string
  selectedPart: PartHealth | null
  resetTick: number
  parts: PartHealth[]
  controlsRef: React.RefObject<OrbitControlsImpl | null>
  flyingRef: React.MutableRefObject<boolean>
}) {
  const { camera } = useThree()
  const targetPos = useRef(DEFAULT_CAM_POS.clone())
  const targetLook = useRef(DEFAULT_CAM_LOOK.clone())

  useEffect(() => {
    const pos = selectedPart?.camera?.pos
    const look = selectedPart?.camera?.look
    if (pos && pos.length === 3) {
      targetPos.current.set(pos[0] * 1.35, pos[1] * 1.25, pos[2] * 1.35)
    } else {
      targetPos.current.copy(DEFAULT_CAM_POS)
    }
    if (look && look.length === 3) {
      targetLook.current.set(look[0], look[1], look[2])
    } else {
      targetLook.current.copy(DEFAULT_CAM_LOOK)
    }
    flyingRef.current = true
  }, [selectedPart?.part_id, resetTick, flyingRef])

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

    const lookPt = controlsRef.current?.target ?? DEFAULT_CAM_LOOK
    window.__forgeScene = {
      machineId,
      cameraDistance: Number(camera.position.distanceTo(lookPt).toFixed(4)),
      parts: parts.map((p) => ({
        id: p.part_id,
        namur: p.namur_code,
        risk: p.risk_ema,
        data_source: p.data_source,
      })),
    }
  })

  return null
}

function HousingPanels({ transparent }: { transparent: boolean }) {
  // Disable raycasting on housing panels so clicks always reach inner parts
  const noopRaycast = () => null
  return (
    <group name="housing_panels">
      <mesh position={[0, 0.55, 0.68]} raycast={noopRaycast}>
        <boxGeometry args={[2.05, 1.05, 0.03]} />
        <meshStandardMaterial
          color="#334155"
          transparent
          opacity={transparent ? 0.1 : 0.42}
          roughness={0.4}
          depthWrite={false}
        />
      </mesh>
      <mesh position={[0, 1.12, 0.1]} raycast={noopRaycast}>
        <boxGeometry args={[2.05, 0.04, 1.2]} />
        <meshStandardMaterial
          color="#1e293b"
          transparent
          opacity={transparent ? 0.12 : 0.65}
          roughness={0.5}
          depthWrite={false}
        />
      </mesh>
    </group>
  )
}

function TwinPartMesh({
  part,
  selected,
  onSelect,
  onHover,
}: {
  part: PartHealth
  selected: boolean
  onSelect: (id: string) => void
  onHover: (part: PartHealth | null) => void
}) {
  const meshRef = useRef<THREE.Mesh>(null)
  const [hovered, setHovered] = useState(false)
  const layout = PART_LAYOUT[part.part_id] ?? {
    position: [0, 0.4, 0] as [number, number, number],
    size: [0.3, 0.3, 0.3] as [number, number, number],
    shape: 'box' as const,
  }

  useFrame(({ clock }) => {
    if (!meshRef.current) return
    const mat = meshRef.current.material as THREE.MeshStandardMaterial
    if (part.namur_code === 'F' || part.namur_code === 'O') {
      const pulse = 0.5 + 0.5 * Math.sin(clock.getElapsedTime() * 6.0)
      mat.emissiveIntensity = 0.25 + 0.65 * pulse
    } else {
      mat.emissiveIntensity = selected ? 0.38 : hovered ? 0.24 : 0.12
    }
  })

  const color = part.namur_color || '#3b82f6'

  return (
    <group name={part.mesh || part.part_id} position={layout.position}>
      <mesh
        ref={meshRef}
        castShadow
        receiveShadow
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
        {layout.shape === 'cylinder' ? (
          <cylinderGeometry args={[layout.size[0], layout.size[0], layout.size[1], 24]} />
        ) : (
          <boxGeometry args={layout.size} />
        )}
        <meshStandardMaterial
          color={color}
          emissive={color}
          emissiveIntensity={0.15}
          roughness={0.32}
          metalness={0.45}
        />
      </mesh>

      {/* Selection outline */}
      {selected && (
        <mesh raycast={() => null} scale={[1.08, 1.04, 1.08]}>
          {layout.shape === 'cylinder' ? (
            <cylinderGeometry args={[layout.size[0], layout.size[0], layout.size[1], 16]} />
          ) : (
            <boxGeometry args={layout.size} />
          )}
          <meshBasicMaterial color="#22d3ee" wireframe />
        </mesh>
      )}
    </group>
  )
}

export function MachineTwin3D({
  machineId,
  parts,
  selectedPartId,
  dataSource,
  activePreset,
  onSelectPart,
}: {
  machineId: string
  parts: PartHealth[]
  selectedPartId: string | null
  dataSource: DataSourceKind
  activePreset?: string | null
  onSelectPart: (id: string | null) => void
}) {
  const [interiorOpen, setInteriorOpen] = useState(false)
  const [hoveredPart, setHoveredPart] = useState<PartHealth | null>(null)
  const [resetTick, setResetTick] = useState(0)
  const controlsRef = useRef<OrbitControlsImpl | null>(null)
  const flyingRef = useRef(false)
  const selectedPart = parts.find((p) => p.part_id === selectedPartId) ?? null
  const isTransparent = interiorOpen || selectedPart !== null

  return (
    <div
      data-testid="twin-canvas-container"
      className="relative h-[460px] w-full overflow-hidden rounded-lg border border-slate-800 bg-slate-950"
    >
      <Canvas
        shadows
        camera={{ position: [1.9, 1.5, 2.2], fov: 42 }}
        onPointerMissed={() => {
          setInteriorOpen(false)
          onSelectPart(null)
          setResetTick((t) => t + 1)
        }}
        onClick={() => setInteriorOpen(true)}
      >
        <color attach="background" args={['#020617']} />
        <ambientLight intensity={0.6} />
        <directionalLight position={[3, 5, 3]} intensity={1.15} castShadow />
        <pointLight position={[-2, 2, -2]} intensity={0.45} />

        {/* Machine base frame */}
        <mesh position={[0, -0.06, 0]} receiveShadow>
          <boxGeometry args={[2.1, 0.12, 1.3]} />
          <meshStandardMaterial color="#1e293b" roughness={0.7} metalness={0.4} />
        </mesh>
        <mesh position={[0, 0.55, -0.25]} receiveShadow castShadow>
          <boxGeometry args={[0.45, 1.1, 0.3]} />
          <meshStandardMaterial color="#334155" roughness={0.6} metalness={0.5} />
        </mesh>

        <HousingPanels transparent={isTransparent} />

        {parts.map((part) => (
          <TwinPartMesh
            key={part.part_id}
            part={part}
            selected={part.part_id === selectedPartId}
            onSelect={(id) => {
              setInteriorOpen(true)
              onSelectPart(id)
            }}
            onHover={setHoveredPart}
          />
        ))}

        <CameraRig
          machineId={machineId}
          selectedPart={selectedPart}
          resetTick={resetTick}
          parts={parts}
          controlsRef={controlsRef}
          flyingRef={flyingRef}
        />
        <ContactShadows position={[0, 0.001, 0]} opacity={0.45} scale={4} blur={2} />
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

      {/* Top-left HUD: active preset, data source & per-part NAMUR legend */}
      <div className="pointer-events-none absolute top-3 left-3 flex flex-col gap-1.5 rounded border border-slate-800/90 bg-slate-950/85 p-2.5 text-[11px] backdrop-blur-sm">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-slate-200">
            {activePreset ? `Replay: ${activePreset}` : 'Live Telemetry'}
          </span>
          <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] text-cyan-300">
            source: {dataSource}
          </span>
        </div>
        <div className="flex flex-col gap-0.5">
          {parts.map((p) => (
            <div key={p.part_id} className="flex items-center justify-between gap-3">
              <span className="flex items-center gap-1.5 text-slate-300">
                <span className="h-2 w-2 rounded-full" style={{ backgroundColor: p.namur_color }} />
                <span>{p.part_id}</span>
              </span>
              <span className="font-mono text-slate-400">
                {p.namur_code} · {p.risk_ema.toFixed(0)}
              </span>
            </div>
          ))}
        </div>
      </div>

      {/* Hover / Selected label */}
      {(hoveredPart || selectedPart) && (
        <div className="pointer-events-none absolute bottom-11 left-3 rounded border border-cyan-500/40 bg-slate-950/90 px-2.5 py-1 text-xs text-slate-100">
          {(hoveredPart ?? selectedPart)?.label} · NAMUR {(hoveredPart ?? selectedPart)?.namur_code} · Risk{' '}
          {(hoveredPart ?? selectedPart)?.risk_ema.toFixed(1)}
        </div>
      )}

      <div className="pointer-events-none absolute bottom-3 left-3 rounded border border-slate-800 bg-slate-950/80 px-2.5 py-1 text-[11px] text-slate-400">
        Scroll to zoom · Drag to orbit · Right-drag to pan · Click part to inspect
      </div>

      <button
        type="button"
        onClick={() => {
          setInteriorOpen(false)
          onSelectPart(null)
          setResetTick((t) => t + 1)
        }}
        className="absolute top-3 right-3 rounded border border-slate-700 bg-slate-900/90 px-2.5 py-1 text-xs font-medium text-slate-200 hover:border-cyan-400"
      >
        Reset View
      </button>
    </div>
  )
}
