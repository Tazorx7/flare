import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Served by FastAPI at /review (see backend/app/main.py).
export default defineConfig({
  base: '/review/',
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
})
