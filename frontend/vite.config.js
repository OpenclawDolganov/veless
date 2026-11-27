import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'

// Dev-режим: HMR на 5173, API проксируется на бэкенд (8000).
// Прод: `npm run build` → dist/ раздаёт FastAPI (backend/app/main.py).
export default defineConfig({
  plugins: [
    react(),
    {
      name: 'sw-version',
      apply: 'build',
      closeBundle() {
        const f = resolve(process.cwd(), 'dist/sw.js')
        const src = readFileSync(f, 'utf8')
        const id = Date.now().toString(36)
        writeFileSync(f, src.replace(/const VERSION = '[^']*'/, `const VERSION = 'veles-${id}'`))
        console.log('[sw-version] veles-' + id)
      },
    },
  ],
  server: {
    host: '0.0.0.0',
    port: 5173,
    strictPort: false,
    proxy: {
      '/api': { target: process.env.VELES_API || 'http://127.0.0.1:8000', changeOrigin: true },
    },
  },
  preview: { host: '0.0.0.0', port: 4173 },
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    sourcemap: false,
    chunkSizeWarningLimit: 900,
    rollupOptions: {
      output: {
        manualChunks: {
          react: ['react', 'react-dom', 'react-router-dom'],
        },
      },
    },
  },
})
