import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    // Allow host.docker.internal for ZAP scans from Docker container
    // Also allow localhost and 127.0.0.1 for normal development
    allowedHosts: ['localhost', '127.0.0.1', 'host.docker.internal'],
  },
})
