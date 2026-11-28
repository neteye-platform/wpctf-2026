import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig({
  plugins: [vue()],
  server: {
    // Dev convenience only: lets `npm run dev` here talk to a backend
    // started separately on :9000. Production is served same-origin by
    // the Express backend (see ../backend/src/server.ts), so none of this
    // applies to the built artifact.
    proxy: {
      "/employees": "http://127.0.0.1:9000",
      "/health": "http://127.0.0.1:9000",
    },
  },
  build: {
    outDir: "dist",
  },
});
