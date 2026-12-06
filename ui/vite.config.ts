import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` proxies the API to `python -m examgen ui` on port 8200.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/ui-api": "http://127.0.0.1:8200" },
  },
});
