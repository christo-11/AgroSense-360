import { Canvas } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import type { FarmerPlot, FarmerWeatherResponse } from "../api";

function healthColor(status: string | undefined) {
  if (status === "healthy") return "#06B6D4";
  if (status === "watch") return "#F59E0B";
  if (status === "stress") return "#F43F5E";
  return "#64748B";
}

function CropCanopy({ crop, health }: { crop: string; health: string }) {
  const name = crop.toLowerCase();
  const palms = name.includes("coconut") || name.includes("arecanut");
  const banana = name.includes("banana");
  const paddy = name.includes("rice");
  const vine = name.includes("pepper") || name.includes("rubber");
  const leaf = palms ? "#76a957" : banana ? "#65a94f" : paddy ? "#9bbd55" : vine ? "#4f9958" : "#83ad59";
  return (
    <group position={[0, 0.2, 0]}>
      {palms ? (
        <>
          <mesh position={[0, 0.6, 0]} castShadow><cylinderGeometry args={[0.08, 0.13, 1.2, 7]} /><meshStandardMaterial color="#9b8050" roughness={0.94} /></mesh>
          {Array.from({ length: 7 }, (_, index) => <mesh key={index} position={[0, 1.1 + (index % 2) * 0.04, 0]} rotation={[0.15, (index / 7) * Math.PI * 2, (index % 2 ? -1 : 1) * 0.5]} castShadow><coneGeometry args={[0.12, 0.9, 5]} /><meshStandardMaterial color={leaf} roughness={0.78} /></mesh>)}
        </>
      ) : banana ? (
        <>
          <mesh position={[0, 0.52, 0]}><cylinderGeometry args={[0.13, 0.17, 1.04, 7]} /><meshStandardMaterial color="#56834a" roughness={0.88} /></mesh>
          {Array.from({ length: 6 }, (_, index) => <mesh key={index} position={[0, 0.84 + (index % 2) * 0.12, 0]} rotation={[0.1, (index / 6) * Math.PI * 2, index % 2 ? 0.72 : -0.72]} castShadow><coneGeometry args={[0.16, 1.05, 5]} /><meshStandardMaterial color={leaf} roughness={0.8} /></mesh>)}
        </>
      ) : paddy ? (
        <>
          {[-0.35, -0.12, 0.12, 0.35].map((x) => <group key={x} position={[x, 0, 0]}><mesh position={[0, 0.47, 0]}><cylinderGeometry args={[0.025, 0.04, 0.94, 5]} /><meshStandardMaterial color="#739449" /></mesh><mesh position={[0.1, 0.72, 0]} rotation={[0, 0, -0.7]}><coneGeometry args={[0.07, 0.55, 5]} /><meshStandardMaterial color="#a9bf61" /></mesh></group>)}
        </>
      ) : vine ? (
        <>
          <mesh position={[0, 0.53, 0]}><cylinderGeometry args={[0.07, 0.1, 1.06, 6]} /><meshStandardMaterial color="#80683e" /></mesh>
          {Array.from({ length: 6 }, (_, index) => <mesh key={index} position={[Math.cos(index) * 0.22, 0.35 + index * 0.13, Math.sin(index) * 0.2]} rotation={[0.25, index, (index % 2 ? 1 : -1) * 0.6]} castShadow><sphereGeometry args={[0.19, 7, 5]} /><meshStandardMaterial color={leaf} roughness={0.8} /></mesh>)}
        </>
      ) : (
        <>
          <mesh position={[0, 0.42, 0]}><cylinderGeometry args={[0.07, 0.1, 0.84, 6]} /><meshStandardMaterial color="#80683e" /></mesh>
          {[-0.25, 0, 0.25].map((x, index) => <mesh key={x} position={[x, 0.65 + (index % 2) * 0.12, 0]} rotation={[0.1, 0, index % 2 ? 0.45 : -0.45]} castShadow><sphereGeometry args={[0.27, 8, 6]} /><meshStandardMaterial color={leaf} roughness={0.78} /></mesh>)}
        </>
      )}
      <mesh position={[0, 0.1, 0]} rotation={[-Math.PI / 2, 0, 0]}><ringGeometry args={[0.62, 0.69, 24]} /><meshBasicMaterial color={health} transparent opacity={0.88} /></mesh>
    </group>
  );
}

export default function FarmerFieldScene({
  plots,
  weather,
  selectedSlot,
  onSelect,
}: {
  plots: FarmerPlot[];
  weather: FarmerWeatherResponse | null;
  selectedSlot: number | null;
  onSelect: (slot: number) => void;
}) {
  const plotsBySlot = new Map(plots.map((plot) => [plot.grid_slot, plot]));
  const healthById = new Map(weather?.plant_health.map((item) => [item.plot_id, item]) ?? []);
  return (
    <Canvas
      dpr={[1, 1.35]}
      camera={{ position: [9, 10, 12], fov: 36 }}
      shadows
      gl={{ antialias: true, powerPreference: "low-power" }}
      aria-label="Interactive three-dimensional crop field"
    >
      <color attach="background" args={["#07110d"]} />
      <fog attach="fog" args={["#07110d", 16, 29]} />
      <hemisphereLight args={["#bfe8ff", "#31432e", 1.1]} />
      <ambientLight intensity={0.35} />
      <directionalLight
        position={[7, 12, 5]}
        intensity={2.4}
        castShadow
        shadow-mapSize-width={1024}
        shadow-mapSize-height={1024}
      />
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.28, 0]} receiveShadow>
        <planeGeometry args={[13, 13, 28, 28]} />
        <meshStandardMaterial color="#1d3324" roughness={0.92} />
      </mesh>
      {Array.from({ length: 16 }, (_, slot) => {
        const plot = plotsBySlot.get(slot);
        const health = plot ? healthById.get(plot.id) : undefined;
        const selected = selectedSlot === slot;
        const color = plot ? healthColor(health?.status) : "#252A35";
        const x = ((slot % 4) - 1.5) * 2.05;
        const z = (Math.floor(slot / 4) - 1.5) * 2.05;
        return (
          <group key={slot} position={[x, 0, z]}>
            <mesh
              position={[0, 0, 0]}
              onClick={(event) => {
                event.stopPropagation();
                onSelect(slot);
              }}
              onPointerOver={() => { document.body.style.cursor = "pointer"; }}
              onPointerOut={() => { document.body.style.cursor = "auto"; }}
            >
              <boxGeometry args={[1.88, 0.18, 1.88]} />
              <meshStandardMaterial
                color={color}
                emissive={color}
                emissiveIntensity={selected ? 0.38 : plot ? 0.12 : 0.02}
                roughness={0.78}
                transparent
                opacity={plot ? 0.83 : 0.56}
              />
            </mesh>
            {plot && (
              <CropCanopy crop={plot.crop} health={color} />
            )}
            <mesh position={[0, 0.1, 0]}>
              <boxGeometry args={[1.94, 0.035, 1.94]} />
              <meshBasicMaterial
                color={selected ? "#F59E0B" : plot ? color : "#4B5563"}
                wireframe
                transparent
                opacity={selected ? 1 : 0.5}
              />
            </mesh>
          </group>
        );
      })}
      <OrbitControls
        enableDamping
        dampingFactor={0.08}
        minDistance={8}
        maxDistance={20}
        maxPolarAngle={Math.PI / 2.05}
      />
    </Canvas>
  );
}
