import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev Vite inverte /api e /health verso l'engine (127.0.0.1:8000).
// In Tauri/Capacitor si usa VITE_ORCA_ENGINE (URL assoluto dell'engine).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/health": "http://127.0.0.1:8000",
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
