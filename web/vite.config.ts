import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// GitHub Pages serves the app from /claim-assistant/; dev serves from /.
// Override with VITE_BASE (e.g. "/" for a custom domain).
export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const base = env.VITE_BASE || (command === "build" ? "/claim-assistant/" : "/");
  return {
    base,
    plugins: [react()],
    server: { port: 5173, strictPort: false },
  };
});
