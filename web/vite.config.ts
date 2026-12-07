import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

/**
 * In dev the page is served by Vite on 5173 and the API by uvicorn on 8611.
 * The proxy puts them on one origin, which is not a convenience: the session
 * id lives in sessionStorage and goes out as a header, and a cross-origin
 * setup would drag CORS preflights and a second set of rules into every
 * request for no gain. One origin in dev also means one origin in the
 * packaged build, so the client's API_BASE of "/api" is the same string in
 * both -- there is no environment switch to get wrong.
 *
 * ws: true on the same entry is what carries /api/ws/resources through.
 */
const API_TARGET = process.env.VEDA_API ?? "http://127.0.0.1:8611";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    proxy: {
      "/api": { target: API_TARGET, changeOrigin: true, ws: true },
    },
  },
});
