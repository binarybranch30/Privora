"use client";

import { Html, Line } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { StreamEvent } from "@/lib/api";
import { glowTexture, usePrefersReducedMotion, useWebGL } from "./support";

export type NetNode = { id: string; label: string; sub?: string; side: "agent" | "service"; tone?: "allow" | "hold" | "block" | "neutral" };
export type NetEdge = { id: string; agent: string; service: string; tone: "allow" | "hold" | "block" | "neutral"; enabled: boolean };

const TONE = { allow: "#3ccb95", hold: "#f2b45a", block: "#e5555f", neutral: "#6f7d9f" };
const GATE = new THREE.Vector3(0, 0, 0);

function layout(nodes: NetNode[]) {
  const place = new Map<string, THREE.Vector3>();
  for (const side of ["agent", "service"] as const) {
    const group = nodes.filter(node => node.side === side);
    group.forEach((node, index) => {
      const spread = Math.min(5.6, 0.9 * Math.max(group.length - 1, 1));
      const y = group.length === 1 ? 0 : spread / 2 - (index / (group.length - 1)) * spread;
      const x = side === "agent" ? -4.4 : 4.4;
      place.set(node.id, new THREE.Vector3(x + Math.abs(y) * (side === "agent" ? 0.18 : -0.18), y, Math.cos(index * 1.7) * 0.2));
    });
  }
  return place;
}

function curve(a: THREE.Vector3, b: THREE.Vector3) {
  const mid = a.clone().lerp(b, 0.5);
  mid.z += 0.6;
  return new THREE.QuadraticBezierCurve3(a, mid, b);
}

function Gate({ busyRef }: { busyRef: React.MutableRefObject<number> }) {
  const ring = useRef<THREE.Mesh>(null);
  const halo = useRef<THREE.Sprite>(null);
  const texture = useMemo(() => glowTexture(), []);
  useFrame((frame, delta) => {
    busyRef.current = Math.max(0, busyRef.current - delta * 0.8);
    if (ring.current) ring.current.rotation.z += delta * 0.4;
    if (halo.current) halo.current.scale.setScalar(1.7 + busyRef.current * 0.8 + Math.sin(frame.clock.elapsedTime * 1.5) * 0.05);
  });
  return <group>
    <sprite ref={halo}><spriteMaterial map={texture} color="#8b6cff" transparent opacity={0.6} depthWrite={false} blending={THREE.AdditiveBlending} /></sprite>
    <mesh><icosahedronGeometry args={[0.32, 1]} /><meshBasicMaterial color="#b4a3ff" wireframe /></mesh>
    <mesh ref={ring} rotation={[1.2, 0, 0]}><torusGeometry args={[0.62, 0.008, 6, 120]} /><meshBasicMaterial color="#71d6f0" transparent opacity={0.6} /></mesh>
    <Html position={[0, -0.95, 0]} center><span className="net-label gate">Privora gate</span></Html>
  </group>;
}

type Particle = { edge: string; kind: "allow" | "hold" | "block"; born: number };

function Traffic({ edges, place, subscribe, busyRef, reduced }: {
  edges: NetEdge[]; place: Map<string, THREE.Vector3>; subscribe: (l: (events: StreamEvent[]) => void) => () => void;
  busyRef: React.MutableRefObject<number>; reduced: boolean;
}) {
  const mesh = useRef<THREE.InstancedMesh>(null);
  const particles = useRef<Particle[]>([]);
  const clock = useRef(0);
  const dummy = useMemo(() => new THREE.Object3D(), []);
  const colors = useMemo(() => ({ allow: new THREE.Color(TONE.allow), hold: new THREE.Color(TONE.hold), block: new THREE.Color(TONE.block) }), []);
  const curves = useMemo(() => {
    const map = new Map<string, { inbound: THREE.QuadraticBezierCurve3; outbound: THREE.QuadraticBezierCurve3 }>();
    for (const edge of edges) {
      const a = place.get(edge.agent), b = place.get(edge.service);
      if (a && b) map.set(edge.id, { inbound: curve(a, GATE), outbound: curve(GATE, b) });
    }
    return map;
  }, [edges, place]);

  useEffect(() => subscribe(events => {
    for (const event of events.slice(-30)) {
      const edge = edges.find(item => item.agent === event.actor_id && item.service === event.provider_id);
      if (!edge) continue;
      const kind = event.status === "DELIVERED" || event.status === "ADMITTED" || event.status === "RESUMED" ? "allow"
        : event.status === "WAITING_POLICY" ? "hold" : ["BLOCKED", "EXPIRED", "INTERRUPTED", "FAILED"].includes(event.status) ? "block" : null;
      if (kind) particles.current.push({ edge: edge.id, kind, born: clock.current + Math.random() * 0.4 });
    }
    particles.current = particles.current.slice(-80);
  }), [subscribe, edges]);

  useFrame((_, delta) => {
    clock.current += delta;
    const now = clock.current, leg = reduced ? 0.3 : 1.1;
    particles.current = particles.current.filter(p => now - p.born < leg * 2 + 2);
    if (!mesh.current) return;
    let index = 0;
    for (const p of particles.current) {
      const path = curves.get(p.edge);
      const age = now - p.born;
      if (!path || age < 0) continue;
      let position: THREE.Vector3;
      if (age < leg) position = path.inbound.getPoint(age / leg);
      else if (p.kind === "allow") position = path.outbound.getPoint(Math.min(1, (age - leg) / leg));
      else { position = GATE.clone().add(new THREE.Vector3(-0.45, Math.sin(age * 3) * 0.05, 0)); if (age - leg < 0.05) busyRef.current = 1; }
      const remaining = p.kind === "allow" ? 1 - Math.max(0, age - leg * 2) / 2 : 1 - Math.max(0, age - leg) / (leg + 2);
      dummy.position.copy(position);
      dummy.scale.setScalar(0.06 * Math.max(0.2, remaining));
      dummy.updateMatrix();
      mesh.current.setMatrixAt(index, dummy.matrix);
      mesh.current.setColorAt(index, colors[p.kind]);
      index++;
    }
    mesh.current.count = index;
    mesh.current.instanceMatrix.needsUpdate = true;
    if (mesh.current.instanceColor) mesh.current.instanceColor.needsUpdate = true;
  });

  return <instancedMesh ref={mesh} args={[undefined, undefined, 80]} frustumCulled={false}>
    <sphereGeometry args={[1, 10, 10]} /><meshBasicMaterial toneMapped={false} />
  </instancedMesh>;
}

function Scene({ nodes, edges, selected, onSelect, subscribe, reduced }: {
  nodes: NetNode[]; edges: NetEdge[]; selected?: string; onSelect: (id: string) => void;
  subscribe: (l: (events: StreamEvent[]) => void) => () => void; reduced: boolean;
}) {
  const root = useRef<THREE.Group>(null);
  const busy = useRef(0);
  const place = useMemo(() => layout(nodes), [nodes]);
  const [hover, setHover] = useState<string>();
  useFrame((frame, delta) => {
    if (!root.current) return;
    root.current.rotation.y += ((frame.pointer.x * 0.18) - root.current.rotation.y) * Math.min(1, delta * 2);
    root.current.rotation.x += ((-frame.pointer.y * 0.1) - root.current.rotation.x) * Math.min(1, delta * 2);
  });
  const focus = hover ?? selected;
  return <group ref={root}>
    <Gate busyRef={busy} />
    {edges.map(edge => {
      const a = place.get(edge.agent), b = place.get(edge.service);
      if (!a || !b) return null;
      const lit = !focus || focus === edge.agent || focus === edge.service;
      const points = [...curve(a, GATE).getPoints(24), ...curve(GATE, b).getPoints(24)];
      return <Line key={edge.id} points={points} color={edge.enabled ? TONE[edge.tone] : "#3a4560"} lineWidth={edge.enabled ? 1.4 : 1}
        transparent opacity={(edge.enabled ? 0.55 : 0.25) * (lit ? 1 : 0.25)} dashed={!edge.enabled} dashSize={0.12} gapSize={0.1} />;
    })}
    {nodes.map(node => {
      const position = place.get(node.id)!;
      const active = node.id === selected, lit = !focus || focus === node.id || edges.some(e => (e.agent === node.id && e.service === focus) || (e.service === node.id && e.agent === focus));
      return <group key={node.id} position={position}>
        <mesh onClick={event => { event.stopPropagation(); onSelect(node.id); }}
          onPointerOver={event => { event.stopPropagation(); setHover(node.id); document.body.style.cursor = "pointer"; }}
          onPointerOut={() => { setHover(undefined); document.body.style.cursor = ""; }}>
          {node.side === "agent" ? <octahedronGeometry args={[active ? 0.2 : 0.15, 0]} /> : <boxGeometry args={active ? [0.3, 0.3, 0.3] : [0.24, 0.24, 0.24]} />}
          <meshStandardMaterial color={node.side === "agent" ? "#a993ff" : TONE[node.tone ?? "neutral"]} emissive={node.side === "agent" ? "#4b33b8" : TONE[node.tone ?? "neutral"]}
            emissiveIntensity={active ? 0.9 : 0.35} metalness={0.4} roughness={0.35} transparent opacity={lit ? 1 : 0.3} />
        </mesh>
        <Html position={[node.side === "agent" ? -0.3 : 0.3, 0, 0]} center={false} style={{ transform: node.side === "agent" ? "translate(-100%, -50%)" : "translate(0, -50%)", pointerEvents: "none" }}>
          <span className={`net-label ${node.side} ${active ? "active" : ""}`} style={{ opacity: lit ? 1 : 0.35 }}>
            {node.label}{node.sub && <small>{node.sub}</small>}
          </span>
        </Html>
      </group>;
    })}
    <Traffic edges={edges.filter(edge => edge.enabled)} place={place} subscribe={subscribe} busyRef={busy} reduced={reduced} />
  </group>;
}

export function AgentNetwork(props: {
  nodes: NetNode[]; edges: NetEdge[]; selected?: string; onSelect: (id: string) => void;
  subscribe: (l: (events: StreamEvent[]) => void) => () => void;
}) {
  const webgl = useWebGL();
  const reduced = usePrefersReducedMotion();
  if (webgl === false) return <div className="empty"><strong>3D view unavailable</strong>This browser doesn’t support WebGL; the list below has the same information.</div>;
  if (webgl === null) return null;
  return <Canvas dpr={[1, 1.75]} camera={{ position: [0, 0, 10.5], fov: 40 }} aria-label="Network of agents, the Privora gate and services">
    <ambientLight intensity={0.6} />
    <pointLight position={[0, 4, 6]} intensity={40} color="#a993ff" />
    <Scene {...props} reduced={reduced} />
  </Canvas>;
}
