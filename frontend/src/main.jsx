import React, { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'

class AppErrorBoundary extends React.Component {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  componentDidCatch(_error, info) {
    // Component names and source locations help diagnose rendering failures
    // without logging request payloads, credentials, or user-entered values.
    console.error('SmartSpend could not render a view.', info.componentStack)
  }

  render() {
    if (this.state.failed) {
      return (
        <main className="startup-error" role="alert" aria-live="assertive">
          <section className="startup-error-card">
            <h1>SmartSpend could not load this screen</h1>
            <p>Your information is still saved. Refresh the page to try again.</p>
            <button type="button" onClick={() => window.location.reload()}>
              Refresh SmartSpend
            </button>
          </section>
        </main>
      )
    }

    return this.props.children
  }
}

const rootElement = document.getElementById('root')
if (rootElement) {
  createRoot(rootElement).render(
    <StrictMode>
      <AppErrorBoundary>
        <App />
      </AppErrorBoundary>
    </StrictMode>,
  )
} else {
  document.body.textContent = 'SmartSpend could not start. Refresh the page to try again.'
}
