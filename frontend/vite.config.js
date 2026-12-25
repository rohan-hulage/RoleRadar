import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  // During development, API calls go to `uv run roleradar serve`.
  server: { port: 5180, strictPort: true, proxy: { "/api": "http://127.0.0.1:8000" } },
});
