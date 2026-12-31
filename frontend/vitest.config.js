import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    setupFiles: ['./vitest.setup.js'],
    include: ['src/**/*.test.{js,jsx}'],
    globals: true,
    // Staging test support: set VITE_API_BASE_URL to staging URL
    // Can be overridden via: VITE_API_BASE_URL=https://smartspend-api-staging.onrender.com
  },
})