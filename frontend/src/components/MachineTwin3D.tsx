import { useRef, useState } from 'react'
import { Canvas, useFrame } from '@react-three/fiber'
import { ContactShadows, Html, OrbitControls } from '@react-three/drei'
import * as THREE from 'three'
import type { PartHealth } from '../types/forge'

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

function TwinPartMesh({
  part,
  selected,
  onSelect,
}: {
  part: PartHealth
  selected: boolean
  onSelect: (id: string) => void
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
      const pulse = 0.25 + 0.25 * Math.sin(clock.getElapsedTime() * 5.0)
      mat.emissiveIntensity = pulse
    } else {
      mat.emissiveIntensity = selected ? 0.28 : hovered ? 0.18 : 0.06
    }
  })

  return (
    <group position={layout.position}>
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
          document.body.style.cursor = 'pointer'
        }}
        onPointerOut={() => {
          setHovered(false)
          document.body.style.cursor = 'auto'
        }}
      >
        {layout.shape === 'cylinder' ? (
          <cylinderGeometry args={[layout.size[0], layout.size[0], layout.size[1], 24]} />
        ) : (
          <boxGeometry args={layout.size} />
        )}
        <meshStandardMaterial
          color={part.namur_color || '#3b82f6'}
          emissive={part.namur_color || '#3b82f6'}
          emissiveIntensity={0.1}
          roughness={0.35}
          metalness={0.55}
        />
      </mesh>

      {(selected || hovered) && (
        <Html position={[0, layout.size[1] / 2 + 0.16, 0]} center distanceFactor={5}>
          <div className="pointer-events-none whitespace-nowrap rounded border border-slate-700 bg-slate-950/90 px-2 py-0.5 text-[11px] font-medium text-slate-100 shadow">
            {part.label} · {part.namur_code} ({part.risk_ema.toFixed(0)})
          </div>
        </Html>
      )}
    </group>
  )
}

export function MachineTwin3D({
  parts,
  selectedPartId,
  onSelectPart,
}: {
  parts: PartHealth[]
  selectedPartId: string | null
  onSelectPart: (id: string) => void
}) {
  return (
    <div className="relative h-[460px] w-full overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
      <Canvas shadows camera={{ position: [1.7, 1.45, 1.9], fov: 42 }}>
        <color attach="background" args={['#020617']} />
        <ambientLight intensity={0.55} />
        <directionalLight position={[3, 5, 3]} intensity={1.1} castShadow />
        <pointLight position={[-2, 2, -2]} intensity={0.4} />

        {/* Machine base frame (non-clickable structural bed) */}
        <mesh position={[0, -0.06, 0]} receiveShadow>
          <boxGeometry args={[2.1, 0.12, 1.3]} />
          <meshStandardMaterial color="#1e293b" roughness={0.7} metalness={0.4} />
        </mesh>
        {/* Vertical column */}
        <mesh position={[0, 0.55, -0.25]} receiveShadow castShadow>
          <boxGeometry args={[0.45, 1.1, 0.3]} />
          <meshStandardMaterial color="#334155" roughness={0.6} metalness={0.5} />
        </mesh>

        {parts.map((part) => (
          <TwinPartMesh
            key={part.part_id}
            part={part}
            selected={part.part_id === selectedPartId}
            onSelect={onSelectPart}
          />
        ))}

        <ContactShadows position={[0, 0.001, 0]} opacity={0.45} scale={4} blur={2} />
        <OrbitControls makeDefault minDistance={1.1} maxDistance={4.5} maxPolarAngle={Math.PI / 2 - 0.05} />
      </Canvas>

      <div className="pointer-events-none absolute bottom-3 left-3 rounded border border-slate-800 bg-slate-950/80 px-2.5 py-1 text-[11px] text-slate-400">
        Drag to orbit · Scroll to zoom · Click any part to inspect
      </div>
    </div>
  )
}
