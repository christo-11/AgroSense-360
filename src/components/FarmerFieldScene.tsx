import { Canvas } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import type { FarmerPlot, FarmerWeatherResponse } from "../api";

function healthColor(status: string | undefined) {
  if (status === "healthy") return "#06B6D4";
  if (status === "watch") return "#F59E0B";
  if (status === "stress") return "#F43F5E";
  return "#64748B";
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
      dpr={[1, 1.5]}
      camera={{ position: [9, 10, 12], fov: 36 }}
      gl={{ antialias: true, powerPreference: "low-power" }}
      aria-label="Interactive three-dimensional crop field"
    >
      <color attach="background" args={["#090E17"]} />
      <fog attach="fog" args={["#090E17", 18, 30]} />
      <ambientLight intensity={1.4} />
      <directionalLight position={[5, 9, 4]} intensity={2.2} />
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, -0.22, 0]}>
        <planeGeometry args={[12, 12]} />
        <meshStandardMaterial color="#151820" roughness={0.96} />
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
              <group position={[0, 0.28, 0]}>
                <mesh>
                  <cylinderGeometry args={[0.035, 0.06, 0.75, 7]} />
                  <meshStandardMaterial color={color} emissive={color} emissiveIntensity={0.18} />
                </mesh>
                <mesh position={[0.18, 0.19, 0]} rotation={[0, 0, -0.65]}>
                  <sphereGeometry args={[0.2, 8, 6]} />
                  <meshStandardMaterial color="#F59E0B" emissive="#F59E0B" emissiveIntensity={0.24} />
                </mesh>
                <mesh position={[-0.17, 0.06, 0.03]} rotation={[0, 0, 0.65]}>
                  <sphereGeometry args={[0.17, 8, 6]} />
                  <meshStandardMaterial color="#06B6D4" emissive="#06B6D4" emissiveIntensity={0.22} />
                </mesh>
              </group>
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
