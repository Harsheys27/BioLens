import { Canvas, useFrame } from "@react-three/fiber";
import { useMemo, useRef, type RefObject } from "react";
import * as THREE from "three";

type ProgressRef = RefObject<{ value: number }>;
const COUNT = 6000;
const TAU = Math.PI * 2;

function createMorphTargets() {
  const helix = new Float32Array(COUNT * 3);
  const network = new Float32Array(COUNT * 3);
  const rand = (n: number) => {
    const value = Math.sin(n * 127.1 + 311.7) * 43758.5453;
    return value - Math.floor(value);
  };

  for (let i = 0; i < COUNT; i++) {
    const strand = i % 2;
    const t = rand(i + 1);
    const angle = t * Math.PI * 5.2 + strand * Math.PI;
    const radius = 1.1 + 0.13 * Math.sin(t * 14);
    const tubeAngle = rand(i + 901) * TAU;
    const tubeRadius = 0.23 * Math.sqrt(rand(i + 1701));
    const radial = radius + Math.cos(tubeAngle) * tubeRadius;

    helix[i * 3] = Math.cos(angle) * radial;
    helix[i * 3 + 1] = (t - 0.5) * 6.6 + Math.sin(tubeAngle) * tubeRadius;
    helix[i * 3 + 2] = Math.sin(angle) * radial;

    const cluster = i % 18;
    const a = (cluster / 18) * TAU;
    const r = 1.15 + (cluster % 3) * 0.72;
    const spread = 0.18 + rand(i + 2401) * 0.95;
    network[i * 3] = Math.cos(a) * r + (rand(i + 3301) - 0.5) * spread * 2;
    network[i * 3 + 1] = Math.sin(a * 2) * 1.35 + (rand(i + 4201) - 0.5) * spread * 2;
    network[i * 3 + 2] = Math.sin(a) * r + (rand(i + 5101) - 0.5) * spread * 2;
  }
  return { helix, network };
}


function HelixStrands({ progress }: { progress: ProgressRef }) {
  const group = useRef<THREE.Group>(null);
  const strandMaterial = useRef<THREE.MeshStandardMaterial>(null);
  const bridgeMaterial = useRef<THREE.MeshStandardMaterial>(null);
  const curves = useMemo(
    () => [0, 1].map((strand) => new THREE.CatmullRomCurve3(
      Array.from({ length: 180 }, (_, i) => {
        const t = i / 179;
        const angle = t * Math.PI * 5.2 + strand * Math.PI;
        const radius = 1.1 + 0.13 * Math.sin(t * 14);
        return new THREE.Vector3(Math.cos(angle) * radius, (t - 0.5) * 6.6, Math.sin(angle) * radius);
      }),
    )),
    [],
  );
  const bridges = useMemo(
    () => Array.from({ length: 28 }, (_, i) => {
      const t = (i + 0.5) / 28;
      const angle = t * Math.PI * 5.2;
      const radius = 1.1 + 0.13 * Math.sin(t * 14);
      const a = new THREE.Vector3(Math.cos(angle) * radius, (t - 0.5) * 6.6, Math.sin(angle) * radius);
      const b = new THREE.Vector3(-a.x, a.y, -a.z);
      return new THREE.CatmullRomCurve3([a, a.clone().lerp(b, 0.5).add(new THREE.Vector3(0, 0.12, 0.16)), b]);
    }),
    [],
  );

  useFrame(({ clock }, delta) => {
    const fade = 1 - THREE.MathUtils.smoothstep(progress.current.value, 0.12, 0.53);
    if (strandMaterial.current) strandMaterial.current.opacity = fade;
    if (bridgeMaterial.current) bridgeMaterial.current.opacity = fade;
    if (group.current) {
      const target = clock.elapsedTime * 0.16;
      group.current.rotation.y += (target - group.current.rotation.y) * (1 - Math.exp(-delta * 2));
    }
  });

  return (
    <group ref={group} rotation={[0, 0, -0.68]}>
      {curves.map((curve, index) => (
        <mesh key={`strand-${index}`}>
          <tubeGeometry args={[curve, 220, 0.23, 24, false]} />
          <meshStandardMaterial
            ref={index === 0 ? strandMaterial : undefined}
            color={index === 0 ? "#526cff" : "#263bba"}
            metalness={0.78}
            roughness={0.2}
            transparent
            opacity={1}
          />
        </mesh>
      ))}
      {bridges.map((curve, index) => (
        <mesh key={`bridge-${index}`}>
          <tubeGeometry args={[curve, 12, 0.065, 8, false]} />
          <meshStandardMaterial
            ref={index === 0 ? bridgeMaterial : undefined}
            color="#9daeff"
            metalness={0.55}
            roughness={0.24}
            transparent
            opacity={1}
          />
        </mesh>
      ))}
    </group>
  );
}

function MorphParticles({ progress }: { progress: ProgressRef }) {
  const points = useRef<THREE.Points>(null);
  const targets = useMemo(createMorphTargets, []);
  const geometry = useMemo(() => {
    const geo = new THREE.BufferGeometry();
    const attribute = new THREE.BufferAttribute(targets.helix.slice(), 3);
    attribute.setUsage(THREE.DynamicDrawUsage);
    geo.setAttribute("position", attribute);
    return geo;
  }, [targets]);

  useFrame(({ clock }, delta) => {
    const object = points.current;
    if (!object) return;
    const attribute = object.geometry.getAttribute("position") as THREE.BufferAttribute;
    const current = attribute.array as Float32Array;
    const p = THREE.MathUtils.clamp(progress.current.value, 0, 1);
    const morph = THREE.MathUtils.smoothstep(p, 0.2, 0.9);
    const scatter = THREE.MathUtils.smoothstep(p, 0.16, 0.52) * (1 - THREE.MathUtils.smoothstep(p, 0.55, 0.88));
    const time = clock.elapsedTime;
    const ease = 1 - Math.exp(-delta * 9);

    for (let i = 0; i < COUNT * 3; i += 3) {
      const particle = i / 3;
      const dx = Math.sin(time * 0.7 + particle * 0.017) * 0.3 * scatter;
      const dy = Math.cos(time * 0.55 + particle * 0.013) * 0.36 * scatter;
      const dz = Math.sin(time * 0.6 + particle * 0.021) * 0.27 * scatter;
      const tx = THREE.MathUtils.lerp(targets.helix[i], targets.network[i], morph) + dx;
      const ty = THREE.MathUtils.lerp(targets.helix[i + 1], targets.network[i + 1], morph) + dy;
      const tz = THREE.MathUtils.lerp(targets.helix[i + 2], targets.network[i + 2], morph) + dz;
      current[i] += (tx - current[i]) * ease;
      current[i + 1] += (ty - current[i + 1]) * ease;
      current[i + 2] += (tz - current[i + 2]) * ease;
    }
    attribute.needsUpdate = true;
    object.rotation.y += (0.08 + p * 0.16) * delta;
  });

  return (
    <points ref={points} geometry={geometry} frustumCulled={false}>
      <pointsMaterial
        color="#304ffe"
        size={0.035}
        sizeAttenuation
        transparent
        opacity={0.82}
        depthWrite={false}
        blending={THREE.AdditiveBlending}
      />
    </points>
  );
}

export default function HelixScene({ progress }: { progress: ProgressRef }) {
  return (
    <Canvas
      camera={{ position: [0, 0, 11], fov: 42 }}
      dpr={[1, 1.5]}
      gl={{ alpha: true, antialias: true, powerPreference: "high-performance" }}
      onCreated={({ gl }) => gl.setClearColor("#f5f5f2", 0)}
    >
      <ambientLight intensity={1.1} />
      <directionalLight position={[-3, 5, 5]} intensity={2.6} />
      <HelixStrands progress={progress} />
      <MorphParticles progress={progress} />
    </Canvas>
  );
}
