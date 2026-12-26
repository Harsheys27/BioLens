import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useMemo, useRef, type RefObject } from "react";
import * as THREE from "three";

type ProgressRef = RefObject<{ value: number }>;
const COUNT = 6000;
const TAU = Math.PI * 2;

const vertexShader = `
  attribute vec3 aTarget;
  attribute float aSeed;
  uniform float uProgress;
  uniform float uTime;
  uniform float uPixelRatio;
  varying float vAlpha;
  varying float vMix;
  varying float vDepth;

  void main() {
    float morph = smoothstep(0.20, 0.90, uProgress);
    float scatterIn = smoothstep(0.16, 0.52, uProgress);
    float scatterOut = 1.0 - smoothstep(0.55, 0.88, uProgress);
    float scatter = scatterIn * scatterOut;

    vec3 p = mix(position, aTarget, morph);
    float seed = aSeed;
    p.x += sin(uTime * 0.70 + seed * 0.017) * 0.30 * scatter;
    p.y += cos(uTime * 0.55 + seed * 0.013) * 0.36 * scatter;
    p.z += sin(uTime * 0.60 + seed * 0.021) * 0.27 * scatter;

    vec4 mvPosition = modelViewMatrix * vec4(p, 1.0);
    gl_Position = projectionMatrix * mvPosition;

    float depthScale = clamp(10.0 / max(2.0, -mvPosition.z), 0.55, 1.8);
    gl_PointSize = clamp(2.0 * uPixelRatio * depthScale, 1.0, 5.0);
    vAlpha = 0.58 + 0.42 * sin(seed * 0.031);
    vMix = 0.5 + 0.5 * sin(seed * 0.007 + p.y * 0.6);
    vDepth = depthScale;
  }
`;

const fragmentShader = `
  varying float vAlpha;
  varying float vMix;
  varying float vDepth;

  void main() {
    vec2 centered = gl_PointCoord - vec2(0.5);
    float radius = length(centered);
    float soft = 1.0 - smoothstep(0.18, 0.50, radius);
    if (soft < 0.012) discard;

    vec3 forest = vec3(0.012, 0.278, 0.224);
    vec3 lime = vec3(0.733, 0.992, 0.416);
    vec3 highlight = vec3(0.91, 1.0, 0.77);
    vec3 color = mix(forest, lime, smoothstep(0.28, 0.92, vMix));
    color = mix(color, highlight, smoothstep(1.1, 1.8, vDepth) * 0.45);

    float glow = 1.0 - smoothstep(0.02, 0.48, radius);
    gl_FragColor = vec4(color + glow * 0.10, soft * vAlpha * 0.90);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

function createMorphTargets() {
  const helix = new Float32Array(COUNT * 3);
  const network = new Float32Array(COUNT * 3);
  const seeds = new Float32Array(COUNT);
  const rand = (n: number) => {
    const value = Math.sin(n * 127.1 + 311.7) * 43758.5453;
    return value - Math.floor(value);
  };

  for (let i = 0; i < COUNT; i++) {
    seeds[i] = i;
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

    // Procedural visual clusters only; these are not biomedical observations.
    const cluster = i % 18;
    const a = (cluster / 18) * TAU;
    const r = 1.15 + (cluster % 3) * 0.72;
    const spread = 0.18 + rand(i + 2401) * 0.95;
    network[i * 3] = Math.cos(a) * r + (rand(i + 3301) - 0.5) * spread * 2;
    network[i * 3 + 1] = Math.sin(a * 2) * 1.35 + (rand(i + 4201) - 0.5) * spread * 2;
    network[i * 3 + 2] = Math.sin(a) * r + (rand(i + 5101) - 0.5) * spread * 2;
  }
  return { helix, network, seeds };
}

function HelixStrands({ progress }: { progress: ProgressRef }) {
  const group = useRef<THREE.Group>(null);
  const strandMaterial = useRef<THREE.MeshPhysicalMaterial>(null);
  const bridgeMaterial = useRef<THREE.MeshPhysicalMaterial>(null);

  const curves = useMemo(
    () =>
      [0, 1].map(
        (strand) =>
          new THREE.CatmullRomCurve3(
            Array.from({ length: 180 }, (_, i) => {
              const t = i / 179;
              const angle = t * Math.PI * 5.2 + strand * Math.PI;
              const radius = 1.1 + 0.13 * Math.sin(t * 14);
              return new THREE.Vector3(
                Math.cos(angle) * radius,
                (t - 0.5) * 6.6,
                Math.sin(angle) * radius,
              );
            }),
          ),
      ),
    [],
  );

  const bridges = useMemo(
    () =>
      Array.from({ length: 28 }, (_, i) => {
        const t = (i + 0.5) / 28;
        const angle = t * Math.PI * 5.2;
        const radius = 1.1 + 0.13 * Math.sin(t * 14);
        const a = new THREE.Vector3(
          Math.cos(angle) * radius,
          (t - 0.5) * 6.6,
          Math.sin(angle) * radius,
        );
        const b = new THREE.Vector3(-a.x, a.y, -a.z);
        return new THREE.CatmullRomCurve3([
          a,
          a.clone().lerp(b, 0.5).add(new THREE.Vector3(0, 0.12, 0.16)),
          b,
        ]);
      }),
    [],
  );

  useFrame(({ clock }, delta) => {
    const fade = 1 - THREE.MathUtils.smoothstep(progress.current.value, 0.12, 0.53);
    if (strandMaterial.current) strandMaterial.current.opacity = fade;
    if (bridgeMaterial.current) bridgeMaterial.current.opacity = fade;
    if (group.current) {
      const target = clock.elapsedTime * 0.12;
      group.current.rotation.y +=
        (target - group.current.rotation.y) * (1 - Math.exp(-delta * 1.8));
      group.current.rotation.x = Math.sin(clock.elapsedTime * 0.22) * 0.035;
    }
  });

  return (
    <group ref={group} rotation={[0, 0, -0.68]}>
      {curves.map((curve, index) => (
        <mesh key={`strand-${index}`}>
          <tubeGeometry args={[curve, 220, 0.23, 24, false]} />
          <meshPhysicalMaterial
            ref={index === 0 ? strandMaterial : undefined}
            color={index === 0 ? "#034739" : "#08745c"}
            metalness={0.62}
            roughness={0.19}
            clearcoat={1}
            clearcoatRoughness={0.12}
            emissive="#034739"
            emissiveIntensity={0.16}
            transparent
            opacity={1}
          />
        </mesh>
      ))}
      {bridges.map((curve, index) => (
        <mesh key={`bridge-${index}`}>
          <tubeGeometry args={[curve, 12, 0.065, 8, false]} />
          <meshPhysicalMaterial
            ref={index === 0 ? bridgeMaterial : undefined}
            color="#BBFD6A"
            metalness={0.28}
            roughness={0.22}
            emissive="#BBFD6A"
            emissiveIntensity={0.35}
            clearcoat={0.8}
            transparent
            opacity={1}
          />
        </mesh>
      ))}
    </group>
  );
}

function MorphParticles({ progress }: { progress: ProgressRef }) {
  const material = useRef<THREE.ShaderMaterial>(null);
  const targets = useMemo(createMorphTargets, []);
  const geometry = useMemo(() => {
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(targets.helix, 3));
    geo.setAttribute("aTarget", new THREE.BufferAttribute(targets.network, 3));
    geo.setAttribute("aSeed", new THREE.BufferAttribute(targets.seeds, 1));
    geo.computeBoundingSphere();
    return geo;
  }, [targets]);

  const uniforms = useMemo(
    () => ({
      uProgress: { value: 0 },
      uTime: { value: 0 },
      uPixelRatio: { value: 1 },
    }),
    [],
  );

  const pixelRatio = useThree((state) => state.gl.getPixelRatio());

  useFrame(({ clock }) => {
    if (!material.current) return;
    material.current.uniforms.uProgress.value = THREE.MathUtils.clamp(
      progress.current.value,
      0,
      1,
    );
    material.current.uniforms.uTime.value = clock.elapsedTime;
    material.current.uniforms.uPixelRatio.value = Math.min(pixelRatio, 1.5);
  });

  return (
    <points geometry={geometry} frustumCulled={false}>
      <shaderMaterial
        ref={material}
        uniforms={uniforms}
        vertexShader={vertexShader}
        fragmentShader={fragmentShader}
        transparent
        depthWrite={false}
        blending={THREE.AdditiveBlending}
      />
    </points>
  );
}

function CameraChoreography({ progress }: { progress: ProgressRef }) {
  const { camera } = useThree();
  const target = useMemo(() => new THREE.Vector3(), []);

  useFrame(({ clock }, delta) => {
    const p = THREE.MathUtils.clamp(progress.current.value, 0, 1);
    const reveal = THREE.MathUtils.smoothstep(p, 0.18, 0.92);
    const orbit = clock.elapsedTime * 0.10;
    const desiredX = Math.sin(orbit) * 0.20 + reveal * 0.30;
    const desiredY = Math.sin(orbit * 0.7) * 0.12 - reveal * 0.16;
    const desiredZ = 11 - reveal * 1.05 + Math.sin(orbit * 0.6) * 0.08;

    camera.position.x += (desiredX - camera.position.x) * (1 - Math.exp(-delta * 1.15));
    camera.position.y += (desiredY - camera.position.y) * (1 - Math.exp(-delta * 1.15));
    camera.position.z += (desiredZ - camera.position.z) * (1 - Math.exp(-delta * 1.15));
    target.set(reveal * 0.18, -reveal * 0.10, 0);
    camera.lookAt(target);
  });

  return null;
}

function Atmosphere() {
  const group = useRef<THREE.Group>(null);
  const rings = useMemo(
    () => [
      { rotation: [0.45, 0.2, 0.25] as [number, number, number], radius: 3.5 },
      { rotation: [1.1, 0.7, -0.35] as [number, number, number], radius: 4.15 },
    ],
    [],
  );

  useFrame(({ clock }, delta) => {
    if (group.current) {
      group.current.rotation.y += delta * 0.018;
      group.current.rotation.z = Math.sin(clock.elapsedTime * 0.12) * 0.035;
    }
  });

  return (
    <group ref={group}>
      {rings.map((ring, index) => (
        <mesh key={index} rotation={ring.rotation}>
          <torusGeometry args={[ring.radius, 0.004, 6, 180]} />
          <meshBasicMaterial color={index === 0 ? "#BBFD6A" : "#034739"} transparent opacity={0.16} />
        </mesh>
      ))}
    </group>
  );
}

export default function HelixScene({ progress }: { progress: ProgressRef }) {
  return (
    <Canvas
      camera={{ position: [0, 0, 11], fov: 42 }}
      dpr={[1, 1.5]}
      gl={{
        alpha: true,
        antialias: true,
        powerPreference: "high-performance",
      }}
      onCreated={({ gl }) => gl.setClearColor("#f5f5f2", 0)}
    >
      <ambientLight intensity={0.75} />
      <directionalLight position={[-3, 5, 5]} intensity={2.1} color="#f3ffe9" />
      <pointLight position={[4, 1, 3]} intensity={18} distance={12} color="#BBFD6A" />
      <pointLight position={[-4, -2, -3]} intensity={12} distance={11} color="#08745c" />
      <CameraChoreography progress={progress} />
      <Atmosphere />
      <HelixStrands progress={progress} />
      <MorphParticles progress={progress} />
    </Canvas>
  );
}
