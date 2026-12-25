import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

const originalFetch = global.fetch

describe('Cookie-based authentication', () => {
  beforeEach(() => {
    global.fetch = vi.fn()
    vi.stubGlobal('importMeta', {
      env: {
        VITE_API_BASE_URL: 'http://localhost:8000',
        DEV: true,
      },
    })
  })

  afterEach(() => {
    global.fetch = originalFetch
    vi.clearAllMocks()
    vi.unstubAllGlobals()
  })

  describe('Login sets HttpOnly session cookie (not accessible via JS)', () => {
    it('sends form-encoded credentials and does not expose token in JS-readable storage', async () => {
      const mod = await import('./api.js')
      const { login } = mod

      global.fetch
        .mockResolvedValueOnce({
          ok: true,
          json: async () => ({ csrf_token: 'test-csrf' }),
          status: 200,
        })
        .mockResolvedValueOnce({
          ok: true,
          json: async () => ({ user: { name: 'Test', email: 'test@example.com' } }),
          status: 200,
          headers: new Headers({ 'set-cookie': '__Host-smartspend_session=abc123; HttpOnly; Secure; SameSite=Lax; Path=/' }),
        })

      const result = await login('test@example.com', 'password123')

      expect(result.user.email).toBe('test@example.com')
      const postCall = global.fetch.mock.calls[1]
      // Credentials are sent as form-encoded body (not bearer token)
      expect(postCall[1].body).toBeInstanceOf(URLSearchParams)
      expect(postCall[1].headers['Content-Type']).toBe('application/x-www-form-urlencoded')
      // Cookies are sent with the request
      expect(postCall[1].credentials).toBe('include')
      // No access_token in response body (HttpOnly cookie only)
      expect(result.access_token).toBeUndefined()
    })
  })

  describe('CSRF token handling', () => {
    it('fetches CSRF token before unsafe requests and retries on 403', async () => {
      const mod = await import('./api.js')
      const { apiRequest } = mod

      global.fetch
        .mockResolvedValueOnce({ // CSRF request
          ok: true,
          json: async () => ({ csrf_token: 'csrf-1' }),
          status: 200,
        })
        .mockResolvedValueOnce({ // First POST - 403 CSRF failed
          ok: false,
          status: 403,
          json: async () => ({ detail: 'CSRF validation failed' }),
          clone: () => ({ json: async () => ({ detail: 'CSRF validation failed' }) }),
        })
        .mockResolvedValueOnce({ // Retry CSRF
          ok: true,
          json: async () => ({ csrf_token: 'csrf-2' }),
          status: 200,
        })
        .mockResolvedValueOnce({ // Retry POST
          ok: true,
          json: async () => ({ success: true }),
          status: 200,
        })

      await apiRequest('/test-endpoint', {
        method: 'POST',
        body: JSON.stringify({ key: 'value' }),
      })

      expect(global.fetch).toHaveBeenCalledTimes(4)
      // Verify CSRF token header was sent on retry
      const retryPost = global.fetch.mock.calls[3]
      expect(retryPost[1].headers['X-CSRF-Token']).toBe('csrf-2')
    })

    it('includes CSRF token on POST requests', async () => {
      const mod = await import('./api.js')
      const { apiRequest } = mod

      global.fetch
        .mockResolvedValueOnce({ // CSRF
          ok: true,
          json: async () => ({ csrf_token: 'csrf-token' }),
          status: 200,
        })
        .mockResolvedValueOnce({ // POST
          ok: true,
          json: async () => ({ ok: true }),
          status: 200,
        })

      await apiRequest('/test-endpoint', {
        method: 'POST',
        body: JSON.stringify({ key: 'value' }),
      })

      const postCall = global.fetch.mock.calls[1]
      expect(postCall[1].headers['X-CSRF-Token']).toBe('csrf-token')
    })
  })

  describe('Session handling', () => {
    it('dispatches session-expired event on 401 for non-auth endpoints', async () => {
      const mod = await import('./api.js')
      const { apiRequest } = mod

      const dispatched = []
      const originalDispatch = global.dispatchEvent
      global.dispatchEvent = vi.fn((event) => { dispatched.push(event) })

      global.fetch.mockResolvedValueOnce({
        ok: false,
        status: 401,
        json: async () => ({ detail: 'Unauthorized' }),
      })

      await expect(apiRequest('/transactions')).rejects.toThrow('Unauthorized')

      // Verify session-expired event was dispatched
      const sessionExpired = dispatched.find(e =>
        e && typeof e === 'object' && e.type === 'smartspend:session-expired'
      )
      expect(sessionExpired).toBeDefined()

      global.dispatchEvent = originalDispatch
    })

    it('does not dispatch session-expired on login/register endpoints', async () => {
      const mod = await import('./api.js')
      const { apiRequest } = mod

      const dispatched = []
      const originalDispatch = global.dispatchEvent
      global.dispatchEvent = vi.fn((event) => { dispatched.push(event) })

      global.fetch.mockResolvedValueOnce({
        ok: false,
        status: 401,
        json: async () => ({ detail: 'Unauthorized' }),
      })

      await expect(apiRequest('/auth/login')).rejects.toThrow()

      expect(dispatched.length).toBe(0)

      global.dispatchEvent = originalDispatch
    })
  })

  describe('Network and error handling', () => {
    it('throws network error message when fetch fails', async () => {
      const mod = await import('./api.js')
      const { apiRequest } = mod

      global.fetch.mockRejectedValue(new TypeError('Failed to fetch'))

      await expect(apiRequest('/test-endpoint')).rejects.toThrow(/could not reach the server/i)
    })

    it('throws detail from non-ok response', async () => {
      const mod = await import('./api.js')
      const { apiRequest } = mod

      global.fetch.mockResolvedValueOnce({
        ok: false,
        status: 422,
        json: async () => ({ detail: 'Invalid input' }),
      })

      await expect(apiRequest('/test-endpoint')).rejects.toThrow('Invalid input')
    })
  })

  describe('Registration', () => {
    it('sends registration data with privacy notice version', async () => {
      const mod = await import('./api.js')
      const { register } = mod

      global.fetch
        .mockResolvedValueOnce({
          ok: true,
          json: async () => ({ csrf_token: 'test-csrf' }),
          status: 200,
        })
        .mockResolvedValueOnce({
          ok: true,
          json: async () => ({ user: { name: 'Test', email: 'test@example.com' } }),
          status: 200,
        })

      const result = await register('Test User', 'test@example.com', 'password123')

      expect(result.user.email).toBe('test@example.com')
      const postCall = global.fetch.mock.calls[1]
      const body = JSON.parse(postCall[1].body)
      expect(body.name).toBe('Test User')
      expect(body.email).toBe('test@example.com')
      expect(body.privacy_notice_version).toBe('2026-12-06-v1')
    })
  })
})
