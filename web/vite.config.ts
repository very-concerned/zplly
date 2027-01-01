import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const apiTarget = "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: apiTarget },
      "/healthz": { target: apiTarget },
      "/openapi.json": { target: apiTarget },
    },
  },
  build: {
    outDir: "../zplly/web_static",
    emptyOutDir: true,
    sourcemap: true,
  },
});
