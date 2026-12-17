import { defineConfig } from "vite";
import basicSsl from "@vitejs/plugin-basic-ssl";

// The backend runs on port 8787 by default (port 8000 is often taken). Override with SHADOW_API_PORT.
const apiPort = process.env.SHADOW_API_PORT ?? "8787";

// `npm run dev` serves on http://localhost:5173 (the camera works on localhost).
// `npm run dev:https` serves on your network over HTTPS, so a phone can use its camera.
export default defineConfig(({ mode }) => ({
  plugins: mode === "https" ? [basicSsl()] : [],
  server: {
    port: 5173,
    proxy: { "/api": { target: `http://127.0.0.1:${apiPort}`, changeOrigin: true } },
  },
}));
