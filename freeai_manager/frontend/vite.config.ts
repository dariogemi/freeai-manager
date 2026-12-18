import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Relative base ensures assets load properly behind Home Assistant Ingress prefixes
export default defineConfig({
  base: './',
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8099',
      '/v1': 'http://127.0.0.1:8099',
      '/health': 'http://127.0.0.1:8099',
    },
  },
});
