/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const backend = "http://localhost:8000";

export default defineConfig({
  base: "/dashboard-assets/",
  plugins: [react(), tailwindcss()],
  server: {
    proxy: { "/estates": backend, "/auth": backend, "/chat": backend },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/setupTests.ts"],
    globals: false,
  },
});
