import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    watch: {
      ignored: ["**/.tmp_capture_profile_*/**", "**/.agrosense/**"],
    },
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
    },
  },
  build: {
    chunkSizeWarningLimit: 700,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("/node_modules/three-stdlib/")) return "three-stdlib";
          if (id.includes("/node_modules/@react-three/drei/")) return "react-three-drei";
          if (id.includes("/node_modules/@react-three/fiber/")) return "react-three-fiber";
          if (id.includes("/node_modules/three/")) return "three-core";
          return undefined;
        },
      },
    },
  },
});
