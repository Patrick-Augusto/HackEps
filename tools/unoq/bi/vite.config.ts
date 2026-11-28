import path from 'node:path'
import tailwindcss from '@tailwindcss/vite'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Served by Flask under /granja/ on any public host (ngrok, lhr.life): relative asset paths.
export default defineConfig({
  base: './',
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': path.resolve(__dirname, './src') } },
  // Dev: the API comes from a local serve.py on a copy of the board's DB.
  server: { proxy: { '/granja/api': 'http://127.0.0.1:5097' } },
})
