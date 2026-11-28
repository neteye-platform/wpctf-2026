import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  plugins: [vue()],
  server: {
    proxy: {
      "/api": "http://127.0.0.1:9200",
      "/idp": {
        target: "http://127.0.0.1:9100",
        rewrite: (p) => p.replace(/^\/idp/, ""),
      },
    },
  },
  build: { outDir: "dist" },
});
