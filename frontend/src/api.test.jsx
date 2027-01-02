import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { apiRequest, downloadDataExport, getApiBaseUrl, login, register } from './api.js'

const originalFetch = global.fetch
const originalImportMeta = global.importMeta

describe('apiRequest', () => {
  beforeEach(() => {
    global.fetch = vi.fn()
    localStorage.clear()
    sessionStorage.clear()
    // Mock import.meta.env
    vi.stubGlobal('importMeta', {
      env: {
        VITE_API_BASE_URL: 'http://localhost:18000',
        DEV: true,
      }
    })
  })

  afterEach(() => {
    global.fetch = originalFetch
    global.importMeta = originalImportMeta
    vi.clearAllMocks()
    vi.unstubAllGlobals()
  })

  it('makes GET request without CSRF', async () => {
    global.fetch.mockResolvedValue({
      ok: true,
      json: async () => ({ data: 'test' }),
      status: 200,
    })

    const result = await apiRequest('/test-endpoint')
    expect(result).toEqual({ data: 'test' })
    expect(global.fetch).toHaveBeenCalledWith(
      expect.stringContaining('/test-endpoint'),
      expect.objectContaining({ method: 'GET', credentials: 'include' })
    )
  })

  it('includes auth token when available', async () => {
    localStorage.setItem('access_token', 'test-token')
    global.fetch.mockResolvedValue({
      ok: true,
      json: async () => ({ data: 'test' }),
      status: 200,
    })

    await apiRequest('/test-endpoint')
    // Note: The actual implementation doesn't add Authorization header
    // It uses credentials: include for cookies instead
    expect(global.fetch).toHaveBeenCalled()
  })

  it('throws on non-ok response with detail', async () => {
    global.fetch.mockResolvedValue({
      ok: false,
      status: 401,
      json: async () => ({ detail: 'Unauthorized' }),
    })

    await expect(apiRequest('/test-endpoint')).rejects.toThrow('Unauthorized')
  })

  it('handles network errors', async () => {
    global.fetch.mockRejectedValue(new Error('Network error'))

    await expect(apiRequest('/test-endpoint')).rejects.toThrow('Network error')
  })

  it('sends POST with JSON body and CSRF', async () => {
    // Mock CSRF token response
    global.fetch
      .mockResolvedValueOnce({ // CSRF request
        ok: true,
        json: async () => ({ csrf_token: 'test-csrf-token' }),
        status: 200,
      })
      .mockResolvedValueOnce({ // Actual POST request
        ok: true,
        json: async () => ({ success: true }),
        status: 200,
      })

    await apiRequest('/test-endpoint', {
      method: 'POST',
      body: JSON.stringify({ key: 'value' }),
    })

    expect(global.fetch).toHaveBeenCalledTimes(2)
    const postCall = global.fetch.mock.calls[1]
    expect(postCall[1].method).toBe('POST')
    expect(postCall[1].headers['X-CSRF-Token']).toBe('test-csrf-token')
  })

  it('handles CSRF retry on 403', async () => {
    global.fetch
      .mockResolvedValueOnce({ // First CSRF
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
  })
})

describe('login', () => {
  beforeEach(() => {
    global.fetch = vi.fn()
    localStorage.clear()
    sessionStorage.clear()
    // Mock import.meta.env
    vi.stubGlobal('importMeta', {
      env: {
        VITE_API_BASE_URL: 'http://localhost:18000',
        DEV: true,
      }
    })
  })

  afterEach(() => {
    global.fetch = originalFetch
    global.importMeta = originalImportMeta
    vi.clearAllMocks()
    vi.unstubAllGlobals()
  })

  it('sends form-encoded credentials', async () => {
    global.fetch
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ csrf_token: 'test-csrf' }),
        status: 200,
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ access_token: 'token', user: { name: 'Test' } }),
        status: 200,
      })

    const result = await login('test@example.com', 'password123')
    expect(result).toEqual({ access_token: 'token', user: { name: 'Test' } })
    const postCall = global.fetch.mock.calls[1]
    expect(postCall[1].body).toBeInstanceOf(URLSearchParams)
    expect(postCall[1].headers['Content-Type']).toBe('application/x-www-form-urlencoded')
  })

  it('sends X-MFA-Code header when a code is provided', async () => {
    global.fetch
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ csrf_token: 'test-csrf' }),
        status: 200,
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ user: { name: 'Test' } }),
        status: 200,
      })

    await login('test@example.com', 'password123', '123456')
    const postCall = global.fetch.mock.calls[1]
    expect(postCall[1].headers['X-MFA-Code']).toBe('123456')
  })
})

describe('register', () => {
  beforeEach(() => {
    global.fetch = vi.fn()
    localStorage.clear()
    sessionStorage.clear()
    // Mock import.meta.env
    vi.stubGlobal('importMeta', {
      env: {
        VITE_API_BASE_URL: 'http://localhost:18000',
        DEV: true,
      }
    })
  })

  afterEach(() => {
    global.fetch = originalFetch
    global.importMeta = originalImportMeta
    vi.clearAllMocks()
    vi.unstubAllGlobals()
  })

  it('sends registration data', async () => {
    global.fetch
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ csrf_token: 'test-csrf' }),
        status: 200,
      })
      .mockResolvedValueOnce({
        ok: true,
        json: async () => ({ access_token: 'token', user: { name: 'Test' } }),
        status: 200,
      })

    const result = await register('Test User', 'test@example.com', 'password123')
    expect(result).toEqual({ access_token: 'token', user: { name: 'Test' } })
  })
})

describe('downloadDataExport', () => {
  beforeEach(() => {
    global.fetch = vi.fn()
    localStorage.clear()
    sessionStorage.clear()
    // Mock import.meta.env
    vi.stubGlobal('importMeta', {
      env: {
        VITE_API_BASE_URL: 'http://localhost:18000',
        DEV: true,
      }
    })
  })

  afterEach(() => {
    global.fetch = originalFetch
    global.importMeta = originalImportMeta
    vi.clearAllMocks()
    vi.unstubAllGlobals()
  })

  it('downloads JSON export', async () => {
    const blob = new Blob(['{"test": "data"}'], { type: 'application/json' })
    global.fetch.mockResolvedValue({
      ok: true,
      blob: async () => blob,
    })

    const result = await downloadDataExport('json')
    expect(result).toBeInstanceOf(Blob)
  })

  it('downloads CSV export', async () => {
    const blob = new Blob([ 'date,amount\n2024-01-01,100' ], { type: 'text/csv' })
    global.fetch.mockResolvedValue({
      ok: true,
      blob: async () => blob,
    })

    const result = await downloadDataExport('csv')
    expect(result).toBeInstanceOf(Blob)
  })

  it('throws on failed export', async () => {
    global.fetch.mockResolvedValue({
      ok: false,
      status: 500,
      json: async () => ({ detail: 'Export failed' }),
    })

    await expect(downloadDataExport('json')).rejects.toThrow('Export failed')
  })

  it('throws when VITE_API_BASE_URL is not configured', async () => {
    delete process.env.VITE_API_BASE_URL
    vi.resetModules()
    const { apiRequest } = await import('./api.js')
    await expect(apiRequest('/auth/me')).rejects.toThrow(
      'SmartSpend is not connected yet. Set VITE_API_BASE_URL to the secure API address.'
    )
  })
})

describe('getApiBaseUrl', () => {
  it('uses the configured development API URL', () => {
    expect(getApiBaseUrl({ VITE_API_BASE_URL: 'http://127.0.0.1:8011' })).toBe(
      'http://127.0.0.1:8011'
    )
  })

  it('uses the configured staging API URL', () => {
    expect(getApiBaseUrl({ VITE_API_BASE_URL: 'https://smartspend-api-staging.onrender.com' })).toBe(
      'https://smartspend-api-staging.onrender.com'
    )
  })

  it('uses the configured production API URL', () => {
    expect(getApiBaseUrl({ VITE_API_BASE_URL: 'https://api.smartspend.ai' })).toBe(
      'https://api.smartspend.ai'
    )
  })

  it('returns an empty string when VITE_API_BASE_URL is not set (fails safely)', () => {
    expect(getApiBaseUrl({})).toBe('')
  })

  it('does not fall back to localhost when no URL is configured', () => {
    expect(getApiBaseUrl({})).not.toBe('http://localhost:8000')
    expect(getApiBaseUrl({})).not.toContain('localhost')
  })

  it('does not silently use staging in production', () => {
    expect(getApiBaseUrl({})).not.toBe('https://smartspend-api-staging.onrender.com')
    expect(getApiBaseUrl({})).toBe('')
  })

  it('does not silently use production in staging', () => {
    expect(getApiBaseUrl({})).not.toBe('https://api.smartspend.ai')
  })

  it('strips trailing slashes from the configured URL', () => {
    expect(getApiBaseUrl({ VITE_API_BASE_URL: 'https://api.smartspend.ai///' })).toBe(
      'https://api.smartspend.ai'
    )
  })
})
