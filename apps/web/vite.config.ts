/// <reference types="node" />
import { fileURLToPath } from 'node:url'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vitest/config'

const here = (relative: string) => fileURLToPath(new URL(relative, import.meta.url))

// The API this talks to is the local backend and nothing else. There is no
// other origin in the configuration, in development or in a build.
const port = Number(process.env.VADEMECUM_PORT ?? 8765)
if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('VADEMECUM_PORT must be a valid port')
const LOCAL_API = `http://127.0.0.1:${port}`

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: LOCAL_API,
        changeOrigin: false,
        headers: process.env.VDM_PERSONAL_DESK === '1' ? { 'X-Vademecum-Profile': 'personal' } : {}
      }
    }
  },
  build: {
    outDir: 'dist',
    sourcemap: false,
    rollupOptions: {
      // The service worker is a second entry so it lands at the site root and
      // can claim the whole scope. It shares no module with the app bundle, so
      // rollup emits it self-contained.
      input: { main: here('./index.html'), sw: here('./src/sw/sw.ts') },
      output: {
        entryFileNames: (chunk) => (chunk.name === 'sw' ? 'sw.js' : 'assets/[name]-[hash].js'),
        chunkFileNames: 'assets/[name]-[hash].js',
        assetFileNames: 'assets/[name]-[hash][extname]'
      }
    }
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./tests/setup.ts'],
    include: ['tests/**/*.test.ts', 'tests/**/*.test.tsx'],
    restoreMocks: true,
    // Keep jsdom's per-window storage even when Node provides Web Storage.
    execArgv: ['--no-experimental-webstorage']
  }
})
