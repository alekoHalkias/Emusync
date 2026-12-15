// Separate from electron.vite.config.ts, which vitest does not read.
import { resolve } from "path";
import { defineConfig } from "vitest/config";

export default defineConfig({
  resolve: { alias: { "@": resolve(import.meta.dirname, "renderer/src") } },
  test: { include: ["{electron,renderer/src}/**/*.test.{ts,tsx}"] },
});
