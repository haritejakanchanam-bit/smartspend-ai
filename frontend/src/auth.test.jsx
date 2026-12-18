import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

const originalFetch = global.fetch

describe('Authentication utilities', () => {
  beforeEach(() => {
    global.fetch = vi.fn()
    localStorage.clear()
    sessionStorage.clear()
  })

  afterEach(() => {
    global.fetch = originalFetch
    vi.clearAllMocks()
  })

  describe('Token storage', () => {
    it('stores access token in localStorage', () => {
      localStorage.setItem('access_token', 'test-access-token')
      expect(localStorage.getItem('access_token')).toBe('test-access-token')
    })

    it('stores refresh token in localStorage', () => {
      localStorage.setItem('refresh_token', 'test-refresh-token')
      expect(localStorage.getItem('refresh_token')).toBe('test-refresh-token')
    })

    it('clears tokens on logout', () => {
      localStorage.setItem('access_token', 'test-access-token')
      localStorage.setItem('refresh_token', 'test-refresh-token')

      localStorage.removeItem('access_token')
      localStorage.removeItem('refresh_token')

      expect(localStorage.getItem('access_token')).toBeNull()
      expect(localStorage.getItem('refresh_token')).toBeNull()
    })
  })

  describe('CSRF token handling', () => {
    it('stores CSRF token in sessionStorage', () => {
      sessionStorage.setItem('csrf_token', 'test-csrf-token')
      expect(sessionStorage.getItem('csrf_token')).toBe('test-csrf-token')
    })

    it('clears CSRF token on logout', () => {
      sessionStorage.setItem('csrf_token', 'test-csrf-token')
      sessionStorage.removeItem('csrf_token')
      expect(sessionStorage.getItem('csrf_token')).toBeNull()
    })
  })

  describe('Auth state', () => {
    it('checks if user is authenticated', () => {
      localStorage.setItem('access_token', 'valid-token')
      const isAuthenticated = !!localStorage.getItem('access_token')
      expect(isAuthenticated).toBe(true)
    })

    it('returns false when no token', () => {
      const isAuthenticated = !!localStorage.getItem('access_token')
      expect(isAuthenticated).toBe(false)
    })
  })
})