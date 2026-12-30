import { readFileSync } from "node:fs";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The pages contain parts of these libraries, so their licence texts go along. Vite finds all of them except Tailwind.
const tailwindLicence = {
  name: "tailwind-licence",
  generateBundle() {
    const source = readFileSync(new URL("node_modules/tailwindcss/LICENSE", import.meta.url), "utf8");
    this.emitFile({ type: "asset", fileName: "licences/tailwindcss.txt", source });
  },
};

export default defineConfig({
  plugins: [react(), tailwindcss(), tailwindLicence],
  // Inside the Python package, so that an installed copy has the pages too.
  build: { outDir: "../src/roleradar/web", emptyOutDir: true, license: { fileName: "licences/libraries.md" } },
  // During development, API calls go to `uv run roleradar serve`.
  server: { port: 5180, strictPort: true, proxy: { "/api": "http://127.0.0.1:8000" } },
});
