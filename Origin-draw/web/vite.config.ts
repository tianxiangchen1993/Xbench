import react from '@vitejs/plugin-react';
import {defineConfig} from 'vite';

export default defineConfig({
  plugins: [react()],
  base: './',
  build: {outDir: 'dist', emptyOutDir: true},
  server: {
    proxy: {'/api': {target: process.env.ORIGIN_DRAW_API ?? 'http://127.0.0.1:8765'}},
  },
});
