import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  // tsconfig.json here is a solution file with no compilerOptions, so
  // esbuild would fall back to the classic JSX transform and the tests
  // would need React in scope. Say it once instead.
  esbuild: { jsx: "automatic" },
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/setup.ts"],
    include: ["tests/**/*.test.{ts,tsx}"],
    globals: true,
    restoreMocks: true,
  },
});
