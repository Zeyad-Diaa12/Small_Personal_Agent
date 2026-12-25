import { writeFileSync } from "node:fs";
import { svelte } from "@sveltejs/vite-plugin-svelte";
import { defineConfig, type Plugin } from "vite";

// For the installer's third-party notices (ADR-0020): when SPA_NOTICES_PACKAGES names a file,
// a build writes there the package folders whose code it bundled into the web view.
function bundledPackages(): Plugin {
  return {
    name: "spa-bundled-packages",
    apply: "build",
    generateBundle(_options, bundle) {
      const out = process.env.SPA_NOTICES_PACKAGES;
      if (!out) return;
      const roots = new Set<string>();
      for (const chunk of Object.values(bundle)) {
        if (chunk.type !== "chunk") continue;
        for (const id of Object.keys(chunk.modules)) {
          const m = id.replace(/\\/g, "/").match(/^(.*\/node_modules\/(?:@[^/]+\/)?[^/]+)\//);
          if (m) roots.add(m[1]);
        }
      }
      writeFileSync(out, JSON.stringify([...roots].sort(), null, 2));
    },
  };
}

// Tauri expects a fixed port in development and the build in dist/.
export default defineConfig({
  plugins: [svelte(), bundledPackages()],
  clearScreen: false,
  server: {
    port: 1420,
    strictPort: true,
    host: "127.0.0.1",
    // Cargo watches the Rust side itself. Its build folder holds tens of thousands of files, and
    // watching them kept the page, and so the companion, blank for minutes.
    watch: { ignored: ["**/src-tauri/**"] },
  },
  build: { target: "es2022", outDir: "dist", emptyOutDir: true },
});
