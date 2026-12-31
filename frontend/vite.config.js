import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    react(),
    // Plugin to validate VITE_API_BASE_URL at build time
    {
      name: 'validate-api-base-url',
      config(_config, configEnv) {
        // Vite plugin config hook signature: config(config, env) where
        // env = { command, mode, isSsrBuild, isPreview }.
        // Only validate during production builds (not dev/serve).
        if (configEnv.command !== 'build' || configEnv.mode !== 'production') {
          return
        }

        // Vite embeds .env-file values via import.meta.env but does not copy
        // them to process.env, so merge loadEnv() with process.env
        // (Netlify injects dashboard variables into process.env).
        const fileEnv = loadEnv(configEnv.mode, process.cwd(), '')
        const apiBase = (process.env.VITE_API_BASE_URL || fileEnv.VITE_API_BASE_URL)?.trim()

        if (!apiBase) {
          console.error('BUILD ERROR: VITE_API_BASE_URL is not set.')
          console.error('Set VITE_API_BASE_URL via:')
          console.error('  - Netlify: Environment variables > VITE_API_BASE_URL')
          console.error('  - Production: https://api.smartspend.ai')
          console.error('  - Staging: https://smartspend-api-staging.onrender.com')
          process.exit(1)
        }

        let url
        try {
          url = new URL(apiBase)
        } catch {
          console.error('BUILD ERROR: VITE_API_BASE_URL is not a valid URL:', apiBase)
          process.exit(1)
        }

        if (!['http:', 'https:'].includes(url.protocol)) {
          console.error('BUILD ERROR: VITE_API_BASE_URL must use http: or https:', apiBase)
          process.exit(1)
        }
        if (!url.hostname) {
          console.error('BUILD ERROR: VITE_API_BASE_URL is missing a hostname:', apiBase)
          process.exit(1)
        }
        if (
          url.protocol === 'http:' &&
          !['localhost', '127.0.0.1', '::1'].includes(url.hostname)
        ) {
          console.error('BUILD ERROR: Production VITE_API_BASE_URL must use https: for remote hosts:', apiBase)
          process.exit(1)
        }
        console.log(`[Build] API base URL: ${apiBase}`)
      },
    },
  ],
  server: {
    host: '127.0.0.1',
    // Allow host.docker.internal for ZAP scans from Docker container
    // Also allow localhost and 127.0.0.1 for normal development
    allowedHosts: ['localhost', '127.0.0.1', 'host.docker.internal'],
  },
})