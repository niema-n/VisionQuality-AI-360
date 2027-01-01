// QA harness for the portal's Simulation mode: serves the current sources with Vite and forwards the API and
// WebSocket paths to the isolated gateway (target below), presenting the gateway's own origin because MS02 only accepts
// live streams from its configured origins. Not used by the production image; see docs/l15c-simulation-pilot.md.
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

const target = process.env.VQ_GATEWAY ?? 'https://host.docker.internal:9543';
const origin = process.env.VQ_GATEWAY_ORIGIN ?? 'https://127.0.0.1:9543';
const forward = { target, secure: false, ws: true, changeOrigin: true,
  configure: (proxy: { on: (event: string, handler: (request: { setHeader: (name: string, value: string) => void }) => void) => void }) => {
    proxy.on('proxyReq', (request) => request.setHeader('origin', origin));
    proxy.on('proxyReqWs', (request) => request.setHeader('origin', origin));
  } };

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { host: '0.0.0.0', port: 5173, allowedHosts: true,
    proxy: { '^/ms0[1-7]/': forward, '/runtime-config.json': forward } },
});
