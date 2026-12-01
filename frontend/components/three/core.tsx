"use client";

import { Html } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { StreamEvent } from "@/lib/api";
import type { SecurityState } from "@/lib/workspace";
import { glowTexture, usePrefersReducedMotion, useWebGL } from "./support";

export type CoreReadout = { id: string; label: string; value: string | number; tone?: "allow" | "hold" | "block" | "info"; hint?: string };

const PALETTE: Record<SecurityState, { core: string; ring: string; accent: string }> = {
  protected: { core: "#a993ff", ring: "#8b6cff", accent: "#71d6f0" },
  monitoring: { core: "#9fb6ff", ring: "#6f84ff", accent: "#71d6f0" },
  attention: { core: "#ffcf8a", ring: "#8b6cff", accent: "#f2b45a" },
  critical: { core: "#ff8a92", ring: "#a04a6a", accent: "#e5555f" },
};
const KIND_COLOR = { allow: new THREE.Color("#3ccb95"), hold: new THREE.Color("#f2b45a"), block: new THREE.Color("#e5555f") };
const RINGS = [
  { radius: 1.45, tilt: [1.15, 0.2, 0], speed: 0.16, beads: 5 },
  { radius: 2.0, tilt: [1.35, -0.55, 0.3], speed: -0.11, beads: 7 },
  { radius: 2.6, tilt: [1.62, 0.5, -0.25], speed: 0.07, beads: 9 },
] as const;
const MAX_PULSES = 72;

type Pulse = { kind: "allow" | "hold" | "block"; born: number; from: THREE.Vector3; to: THREE.Vector3; mid: THREE.Vector3 };

function kindOf(event: StreamEvent): Pulse["kind"] | null {
  if (event.status === "DELIVERED" || event.status === "ADMITTED" || event.status === "RESUMED") return "allow";
  if (event.status === "WAITING_POLICY") return "hold";
  if (["BLOCKED", "EXPIRED", "INTERRUPTED", "FAILED"].includes(event.status)) return "block";
  return null;
}

/** A small seeded generator so the dust field is the same on every render (and lint-pure). */
function seeded(seed: number) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function randomOnSphere(radius: number, random: () => number = Math.random) {
  const u = random() * 2 - 1, theta = random() * Math.PI * 2, s = Math.sqrt(1 - u * u);
  return new THREE.Vector3(s * Math.cos(theta), u * 0.7, s * Math.sin(theta)).normalize().multiplyScalar(radius);
}

function Structure({ state, reduced }: { state: SecurityState; reduced: boolean }) {
  const palette = PALETTE[state];
  const root = useRef<THREE.Group>(null);
  const cage = useRef<THREE.Group>(null);
  const rings = useRef<(THREE.Group | null)[]>([]);
  const ringMats = useRef<(THREE.MeshBasicMaterial | null)[]>([]);
  const coreMat = useRef<THREE.MeshBasicMaterial>(null);
  const glow = useRef<THREE.Sprite>(null);
  const lattice = useRef<THREE.LineSegments>(null);
  const texture = useMemo(() => glowTexture(), []);
  const shellEdges = useMemo(() => new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(0.95, 1)), []);
  const cageEdges = useMemo(() => new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(3.15, 1)), []);
  const innerEdges = useMemo(() => new THREE.EdgesGeometry(new THREE.OctahedronGeometry(0.62, 0)), []);
  const ringColor = useMemo(() => new THREE.Color(), []);
  const speed = reduced ? 0.15 : 1;

  useFrame((frame, delta) => {
    const t = frame.clock.elapsedTime;
    if (root.current) {
      // Restrained parallax: the structure leans toward the cursor.
      root.current.rotation.y += ((frame.pointer.x * 0.28) - root.current.rotation.y) * Math.min(1, delta * 2);
      root.current.rotation.x += ((-frame.pointer.y * 0.16) - root.current.rotation.x) * Math.min(1, delta * 2);
    }
    if (cage.current) cage.current.rotation.y -= delta * 0.035 * speed;
    if (lattice.current) { lattice.current.rotation.y += delta * 0.3 * speed; lattice.current.rotation.z += delta * 0.12 * speed; }
    rings.current.forEach((ring, index) => { if (ring) ring.rotation.z += delta * RINGS[index].speed * speed; });
    // Attention and critical send a pulse travelling outward through the rings.
    ringMats.current.forEach((material, index) => {
      if (!material) return;
      const wave = state === "attention" || state === "critical" ? Math.max(0, Math.sin(t * 2.2 - index * 0.9)) : 0;
      ringColor.set(palette.ring).lerp(new THREE.Color(palette.accent), wave * 0.85);
      material.color.copy(ringColor);
      material.opacity = 0.42 + wave * 0.45;
    });
    const breathe = 1 + Math.sin(t * 1.4) * (reduced ? 0.01 : 0.05);
    if (coreMat.current) coreMat.current.color.lerp(new THREE.Color(palette.core), Math.min(1, delta * 3));
    if (glow.current) { glow.current.scale.setScalar(2.6 * breathe); (glow.current.material as THREE.SpriteMaterial).color.lerp(new THREE.Color(palette.core), Math.min(1, delta * 3)); }
  });

  return <group ref={root}>
    <group ref={cage}>
      <lineSegments geometry={cageEdges}><lineBasicMaterial color="#6f84ff" transparent opacity={0.09} /></lineSegments>
    </group>
    {/* core: a lit inner seed, a turning octahedral lattice and a faceted translucent shell */}
    <sprite ref={glow} scale={2.6}><spriteMaterial map={texture} color={palette.core} transparent opacity={0.55} depthWrite={false} blending={THREE.AdditiveBlending} /></sprite>
    <mesh><icosahedronGeometry args={[0.34, 2]} /><meshBasicMaterial ref={coreMat} color={palette.core} /></mesh>
    <lineSegments ref={lattice} geometry={innerEdges}><lineBasicMaterial color={palette.accent} transparent opacity={0.65} /></lineSegments>
    <mesh>
      <icosahedronGeometry args={[0.95, 1]} />
      <meshStandardMaterial color="#1c1640" metalness={0.65} roughness={0.25} transparent opacity={0.28} flatShading depthWrite={false} />
    </mesh>
    <lineSegments geometry={shellEdges}><lineBasicMaterial color="#a993ff" transparent opacity={0.35} /></lineSegments>
    {RINGS.map((ring, index) => <group key={ring.radius} rotation={ring.tilt as unknown as THREE.Euler}>
      <group ref={element => { rings.current[index] = element; }}>
        <mesh>
          <torusGeometry args={[ring.radius, 0.0065, 8, 220]} />
          <meshBasicMaterial ref={element => { ringMats.current[index] = element; }} color={palette.ring} transparent opacity={0.45} />
        </mesh>
        {Array.from({ length: ring.beads }, (_, bead) => {
          const angle = (bead / ring.beads) * Math.PI * 2;
          return <mesh key={bead} position={[Math.cos(angle) * ring.radius, Math.sin(angle) * ring.radius, 0]}>
            <octahedronGeometry args={[bead % 3 === 0 ? 0.055 : 0.034, 0]} />
            <meshBasicMaterial color={bead % 3 === 0 ? palette.accent : "#c9d2ff"} />
          </mesh>;
        })}
      </group>
    </group>)}
    <Dust reduced={reduced} />
  </group>;
}

function Dust({ reduced }: { reduced: boolean }) {
  const points = useRef<THREE.Points>(null);
  const geometry = useMemo(() => {
    const count = 260, positions = new Float32Array(count * 3), random = seeded(7);
    for (let i = 0; i < count; i++) {
      const v = randomOnSphere(3.4 + random() * 2.6, random);
      positions.set([v.x, v.y * 1.2, v.z], i * 3);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    return g;
  }, []);
  useFrame((_, delta) => { if (points.current && !reduced) points.current.rotation.y += delta * 0.01; });
  return <points ref={points} geometry={geometry}><pointsMaterial color="#8fa2d8" size={0.018} transparent opacity={0.5} sizeAttenuation depthWrite={false} /></points>;
}

/** Real decision events travel into the core: delivered passes through, held parks on the inner ring, blocked bursts at the gate. */
function Pulses({ subscribe, reduced }: { subscribe: (listener: (events: StreamEvent[]) => void) => () => void; reduced: boolean }) {
  const mesh = useRef<THREE.InstancedMesh>(null);
  const bursts = useRef<THREE.InstancedMesh>(null);
  const pulses = useRef<Pulse[]>([]);
  const dummy = useMemo(() => new THREE.Object3D(), []);
  const point = useMemo(() => new THREE.Vector3(), []);
  const clock = useRef(0);

  useEffect(() => subscribe(events => {
    for (const event of events.slice(-24)) {
      const kind = kindOf(event);
      if (!kind) continue;
      const from = randomOnSphere(3.3);
      const to = kind === "allow" ? from.clone().multiplyScalar(-1).applyAxisAngle(new THREE.Vector3(0, 1, 0), 0.6)
        : from.clone().setLength(kind === "hold" ? 1.45 : 2.0);
      const mid = kind === "allow" ? new THREE.Vector3(0, 0, 0) : from.clone().lerp(to, 0.5).add(new THREE.Vector3(0, 0.35, 0));
      pulses.current.push({ kind, born: clock.current + Math.random() * 0.6, from, to, mid });
    }
    pulses.current = pulses.current.slice(-MAX_PULSES);
  }), [subscribe]);

  useFrame((_, delta) => {
    clock.current += delta;
    const now = clock.current;
    const travel = reduced ? 0.4 : 1.8;
    pulses.current = pulses.current.filter(p => now - p.born < (p.kind === "hold" ? travel + 7 : travel + 1.2));
    if (!mesh.current || !bursts.current) return;
    let index = 0, burstIndex = 0;
    for (const p of pulses.current) {
      const age = now - p.born;
      if (age < 0) continue;
      const t = Math.min(1, age / travel);
      // quadratic Bézier from the entry point, through the core (delivered) or a lift (held/blocked)
      const a = 1 - t;
      point.copy(p.from).multiplyScalar(a * a).addScaledVector(p.mid, 2 * a * t).addScaledVector(p.to, t * t);
      const fade = p.kind === "hold" && t >= 1 ? Math.max(0, 1 - (age - travel) / 7) : t >= 1 ? Math.max(0, 1 - (age - travel) / 1.2) : 1;
      dummy.position.copy(point);
      dummy.scale.setScalar((p.kind === "allow" ? 0.05 : 0.065) * (0.4 + fade * 0.6));
      dummy.updateMatrix();
      mesh.current.setMatrixAt(index, dummy.matrix);
      mesh.current.setColorAt(index, KIND_COLOR[p.kind]);
      index++;
      if (p.kind === "block" && t >= 1) {
        const k = (age - travel) / 1.2;
        dummy.position.copy(p.to);
        dummy.scale.setScalar(0.08 + k * 0.55);
        dummy.updateMatrix();
        bursts.current.setMatrixAt(burstIndex, dummy.matrix);
        bursts.current.setColorAt(burstIndex, KIND_COLOR.block.clone().multiplyScalar(Math.max(0, 1 - k)));
        burstIndex++;
      }
    }
    mesh.current.count = index;
    bursts.current.count = burstIndex;
    mesh.current.instanceMatrix.needsUpdate = true;
    bursts.current.instanceMatrix.needsUpdate = true;
    if (mesh.current.instanceColor) mesh.current.instanceColor.needsUpdate = true;
    if (bursts.current.instanceColor) bursts.current.instanceColor.needsUpdate = true;
  });

  return <>
    <instancedMesh ref={mesh} args={[undefined, undefined, MAX_PULSES]} frustumCulled={false}>
      <sphereGeometry args={[1, 12, 12]} /><meshBasicMaterial toneMapped={false} />
    </instancedMesh>
    <instancedMesh ref={bursts} args={[undefined, undefined, MAX_PULSES]} frustumCulled={false}>
      <torusGeometry args={[1, 0.04, 6, 40]} /><meshBasicMaterial toneMapped={false} transparent opacity={0.9} blending={THREE.AdditiveBlending} depthWrite={false} />
    </instancedMesh>
  </>;
}

function Readouts({ readouts, onSelect }: { readouts: CoreReadout[]; onSelect?: (id: string) => void }) {
  // The orbit fits the canvas: readouts are HTML about 1.3 units wide, so keep them inside the frame.
  const viewport = useThree(state => state.viewport);
  const rx = Math.max(1.6, Math.min(3.95, viewport.width / 2 - 0.85)), ry = Math.max(1.2, Math.min(2.0, viewport.height / 2 - 0.5));
  const anchors = useMemo(() => readouts.map((_, index) => {
    const angle = -Math.PI / 2 + (index / readouts.length) * Math.PI * 2 + Math.PI / readouts.length;
    return new THREE.Vector3(Math.cos(angle) * rx, Math.sin(angle) * ry, Math.sin(angle) * -0.6);
  }), [readouts, rx, ry]);
  const leaders = useMemo(() => {
    const positions = new Float32Array(anchors.length * 6);
    anchors.forEach((anchor, index) => {
      const near = anchor.clone().setLength(1.15), far = anchor.clone().multiplyScalar(0.86);
      positions.set([near.x, near.y, near.z, far.x, far.y, far.z], index * 6);
    });
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    return geometry;
  }, [anchors]);
  return <>
    <lineSegments geometry={leaders}><lineBasicMaterial color="#8fa2d8" transparent opacity={0.16} /></lineSegments>
    {readouts.map((item, index) => <Html key={item.id} position={anchors[index]} center zIndexRange={[3, 0]}>
      <button type="button" className={`core-readout ${item.tone ?? ""}`} onClick={() => onSelect?.(item.id)} title={item.hint}>
        <span className="value num">{item.value}</span>
        <span className="label">{item.label}</span>
      </button>
    </Html>)}
  </>;
}

export function SecurityCore({ state, readouts, subscribe, onSelect }: {
  state: SecurityState; readouts: CoreReadout[];
  subscribe: (listener: (events: StreamEvent[]) => void) => () => void;
  onSelect?: (id: string) => void;
}) {
  const webgl = useWebGL();
  const reduced = usePrefersReducedMotion();
  const [ready, setReady] = useState(false);
  if (webgl === false) return <CoreFallback state={state} readouts={readouts} onSelect={onSelect} />;
  return <div className="canvas-wrap" style={{ opacity: ready ? 1 : 0, transition: "opacity .9s var(--ease-out)" }}>
    {webgl && <Canvas dpr={[1, 1.75]} camera={{ position: [0, 0.4, 9.2], fov: 38 }} gl={{ antialias: true, powerPreference: "high-performance" }}
      onCreated={() => setReady(true)} aria-label="Privora Security Core: every decision passes through it">
      <ambientLight intensity={0.35} />
      <pointLight position={[4, 3, 4]} intensity={30} color="#8b6cff" />
      <pointLight position={[-4, -2, 3]} intensity={18} color="#71d6f0" />
      <Structure state={state} reduced={reduced} />
      <Pulses subscribe={subscribe} reduced={reduced} />
      <Readouts readouts={readouts} onSelect={onSelect} />
    </Canvas>}
  </div>;
}

/** No WebGL: the same information, drawn flat. */
function CoreFallback({ state, readouts, onSelect }: { state: SecurityState; readouts: CoreReadout[]; onSelect?: (id: string) => void }) {
  const palette = PALETTE[state];
  return <div className="core-fallback">
    <svg viewBox="-120 -120 240 240" aria-hidden="true">
      {[48, 72, 96].map((r, i) => <ellipse key={r} rx={r} ry={r * 0.38} fill="none" stroke={palette.ring} strokeOpacity={0.5 - i * 0.1} transform={`rotate(${-18 + i * 22})`} />)}
      <circle r={16} fill={palette.core} opacity={0.9} />
      <circle r={34} fill="none" stroke={palette.accent} strokeOpacity={0.45} />
    </svg>
    <div className="core-fallback-readouts">
      {readouts.map(item => <button key={item.id} type="button" className={`core-readout ${item.tone ?? ""}`} onClick={() => onSelect?.(item.id)}>
        <span className="value num">{item.value}</span><span className="label">{item.label}</span>
      </button>)}
    </div>
  </div>;
}
