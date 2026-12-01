import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    // The dev server has had bugs that let other machines read local files, so it only
    // listens on this machine. Set VITE_DEV_HOST=0.0.0.0 to test from a phone on purpose.
    host: process.env.VITE_DEV_HOST || '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:5000',
    },
  },
})
