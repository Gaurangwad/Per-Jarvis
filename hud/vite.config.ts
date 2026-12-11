import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Port 1420 is what Tauri expects, and what the core allows as an origin.
export default defineConfig({
  plugins: [react()],
  clearScreen: false,
  server: { port: 1420, strictPort: true, host: "localhost" },
  build: { target: "es2022" },
});
