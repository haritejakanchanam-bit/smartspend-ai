import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  test: {
    environment: 'jsdom',
    setupFiles: ['./vitest.setup.js'],
    include: ['src/**/*.test.{js,jsx}'],
    globals: true,
    // api.js fails closed when VITE_API_BASE_URL is unset, so unit tests
    // (which mock fetch) need an explicit test value or a clean checkout
    // fails every API test. An externally configured value wins (e.g.
    // VITE_API_BASE_URL=https://smartspend-api-staging.onrender.com).
    env: {
      VITE_API_BASE_URL: process.env.VITE_API_BASE_URL || 'http://127.0.0.1:8011',
    },
  },
})