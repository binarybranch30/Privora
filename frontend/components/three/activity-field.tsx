"use client";

import { Html } from "@react-three/drei";
import { Canvas, useFrame } from "@react-three/fiber";
import { useMemo, useRef, useState } from "react";
import * as THREE from "three";
import type { Task } from "@/lib/api";
import { tone } from "@/lib/format";
import { usePrefersReducedMotion, useWebGL } from "./support";

const COLOR = { allow: "#3ccb95", hold: "#f2b45a", block: "#e5555f", neutral: "#7c87a2" };
const WIDTH = 9.5;

function Field({ tasks, onSelect, reduced }: { tasks: Task[]; onSelect: (id: string) => void; reduced: boolean }) {
  const root = useRef<THREE.Group>(null);
  const born = useRef(new Map<string, number>());
  const clock = useRef(0);
  const meshes = useRef(new Map<string, THREE.Mesh>());
  const [hover, setHover] = useState<string>();
  const lanes = useMemo(() => [...new Set(tasks.map(task => task.provider.name))].sort(), [tasks]);
  const ordered = useMemo(() => [...tasks].sort((a, b) => a.updated_at.localeCompare(b.updated_at)), [tasks]);
  const span = useMemo(() => {
    const times = ordered.map(task => new Date(task.updated_at).getTime());
    return { min: Math.min(...times), max: Math.max(...times) };
  }, [ordered]);

  useFrame((frame, delta) => {
    clock.current += delta;
    if (root.current) {
      root.current.rotation.y += ((frame.pointer.x * 0.22) - root.current.rotation.y) * Math.min(1, delta * 2);
      root.current.rotation.x += ((-0.32 - frame.pointer.y * 0.12) - root.current.rotation.x) * Math.min(1, delta * 2);
    }
    for (const [id, mesh] of meshes.current) {
      if (!born.current.has(id)) born.current.set(id, clock.current);
      const age = clock.current - (born.current.get(id) ?? 0);
      const grow = reduced ? 1 : Math.min(1, age / 0.6);
      const target = (id === hover ? 1.8 : 1) * (0.2 + grow * 0.8);
      mesh.scale.setScalar(mesh.scale.x + (target - mesh.scale.x) * Math.min(1, delta * 8));
    }
  });

  const position = (task: Task, index: number) => {
    const t = span.max > span.min ? (new Date(task.updated_at).getTime() - span.min) / (span.max - span.min) : index / Math.max(1, ordered.length - 1);
    const lane = lanes.indexOf(task.provider.name);
    const y = lanes.length > 1 ? 1.6 - (lane / (lanes.length - 1)) * 3.2 : 0;
    return new THREE.Vector3(-WIDTH / 2 + t * WIDTH, y, task.resource.classification === "CONFIDENTIAL" ? 0.5 : -0.5);
  };

  const hovered = ordered.find(task => task.id === hover);
  return <group ref={root}>
    <gridHelper args={[WIDTH + 1, 20, "#26314d", "#161d30"]} rotation={[Math.PI / 2, 0, 0]} position={[0, 0, -1]} />
    {lanes.map((lane, index) => {
      const y = lanes.length > 1 ? 1.6 - (index / (lanes.length - 1)) * 3.2 : 0;
      return <group key={lane}>
        <mesh position={[0, y, 0]}><boxGeometry args={[WIDTH, 0.004, 0.004]} /><meshBasicMaterial color="#3b4870" transparent opacity={0.6} /></mesh>
        <Html position={[-WIDTH / 2 - 0.2, y, 0]} style={{ transform: "translate(-100%, -50%)", pointerEvents: "none" }}><span className="net-label service">{lane}</span></Html>
      </group>;
    })}
    {ordered.map((task, index) => {
      const kind = tone(task.status);
      return <mesh key={task.id} position={position(task, index)} ref={element => { if (element) meshes.current.set(task.id, element); else meshes.current.delete(task.id); }}
        onClick={event => { event.stopPropagation(); onSelect(task.id); }}
        onPointerOver={event => { event.stopPropagation(); setHover(task.id); document.body.style.cursor = "pointer"; }}
        onPointerOut={() => { setHover(undefined); document.body.style.cursor = ""; }}>
        {task.resource.classification === "CONFIDENTIAL" ? <octahedronGeometry args={[0.085, 0]} /> : <sphereGeometry args={[0.06, 12, 12]} />}
        <meshBasicMaterial color={COLOR[kind]} toneMapped={false} />
      </mesh>;
    })}
    {hovered && <Html position={position(hovered, ordered.indexOf(hovered)).add(new THREE.Vector3(0, 0.35, 0))} center style={{ pointerEvents: "none" }}>
      <span className="field-tip"><strong>{hovered.resource.title}</strong>{hovered.actor.name} → {hovered.provider.name}</span>
    </Html>}
  </group>;
}

export function ActivityField({ tasks, onSelect }: { tasks: Task[]; onSelect: (id: string) => void }) {
  const webgl = useWebGL();
  const reduced = usePrefersReducedMotion();
  if (webgl === false) return <div className="empty"><strong>3D view unavailable</strong>The timeline below has the same events.</div>;
  if (webgl === null || tasks.length === 0) return null;
  return <Canvas dpr={[1, 1.75]} camera={{ position: [0, 0.4, 10], fov: 40 }} aria-label="Recent requests in space: time left to right, one lane per service">
    <Field tasks={tasks} onSelect={onSelect} reduced={reduced} />
  </Canvas>;
}
