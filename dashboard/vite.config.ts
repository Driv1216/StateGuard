import { readFileSync } from "node:fs";

import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The font's licence has to travel with every copy of the font.
const fontLicense = {
  name: "font-license",
  apply: "build" as const,
  generateBundle(this: { emitFile: (file: { type: "asset"; fileName: string; source: string }) => string }) {
    this.emitFile({ type: "asset", fileName: "Archivo-LICENSE.txt", source: readFileSync("node_modules/@fontsource-variable/archivo/LICENSE", "utf8") });
  },
};

const backend = "http://127.0.0.1:9471";

// "vite build --mode recorded" builds the public demo from the files in recorded/.
export default defineConfig(({ mode }) => ({
  plugins: [react(), fontLicense],
  base: mode === "recorded" ? "./" : "/",
  publicDir: mode === "recorded" ? "recorded" : false,
  define: { "import.meta.env.VITE_RECORDED": JSON.stringify(mode === "recorded" ? "1" : "") },
  build: {
    outDir: mode === "recorded" ? "dist-recorded" : "../src/stateguard/dashboard/static",
    emptyOutDir: true,
    assetsDir: "assets",
  },
  server: {
    host: "127.0.0.1",
    proxy: {
      "/api/v1": {
        target: backend,
        changeOrigin: true,
        headers: { Origin: backend },
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.ts",
    css: false,
    exclude: ["e2e/**", "node_modules/**"],
  },
}));
