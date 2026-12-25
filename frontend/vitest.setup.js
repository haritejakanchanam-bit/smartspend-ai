/// <reference types="vitest" />

// Provide @testing-library/jest-dom matchers for DOM assertions
// These provide custom matchers like toBeInTheDocument, toHaveClass, etc.
import '@testing-library/jest-dom'

// Provide localStorage and sessionStorage polyfills for jsdom environment
// These will be available as global variables in test files
// Using Object.defineProperty on window so jsdom's getter doesn't block us

// localStorage polyfill
const localStorageStore = {}
Object.defineProperty(window, 'localStorage', {
  value: {
    getItem: (key) => localStorageStore[key] || null,
    setItem: (key, value) => { localStorageStore[key] = String(value) },
    clear: () => { Object.keys(localStorageStore).forEach(k => delete localStorageStore[k]) },
    removeItem: (key) => { delete localStorageStore[key] },
    key: (i) => Object.keys(localStorageStore)[i] || null,
    get length() { return Object.keys(localStorageStore).length }
  },
  configurable: true,
  writable: true
})

// sessionStorage polyfill
const sessionStorageStore = {}
Object.defineProperty(window, 'sessionStorage', {
  value: {
    getItem: (key) => sessionStorageStore[key] || null,
    setItem: (key, value) => { sessionStorageStore[key] = String(value) },
    clear: () => { Object.keys(sessionStorageStore).forEach(k => delete sessionStorageStore[k]) },
    removeItem: (key) => { delete sessionStorageStore[key] },
    key: (i) => Object.keys(sessionStorageStore)[i] || null,
    get length() { return Object.keys(sessionStorageStore).length }
  },
  configurable: true,
  writable: true
})