import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The public website: the desk with a recorded backend (site/public/example), and plain HTML around it.
// Output: web/dist-site/. scripts/build_site.py puts it together with the verifier.
export default defineConfig({
  root: "site",
  base: "./",
  plugins: [react()],
  build: {
    outDir: "../dist-site",
    emptyOutDir: true,
    target: "es2022",
  },
  server: { host: "127.0.0.1", port: 5175, fs: { allow: [".."] } },
});
