import React from "react";
import { Sparkles } from "lucide-react";

function AuthScreen({ mode, form, message, busy, onChange, onSubmit, onModeChange, recoveryForm, setRecoveryForm, _recoveryToken, _recoveryStep, onRecoverySubmit, onBackToLogin }) {
  const isRecovery = ["verify", "reset", "email_change"].includes(mode);

  if (isRecovery) {
    return (
      <div className="auth-screen">
        <form className="auth-card" onSubmit={onRecoverySubmit}>
          <div className="brand-icon auth-mark"><Sparkles size={20} /></div>
          <h1>SmartSpend AI</h1>
          {mode === "verify" && (
            <>
              <p>Verify your email address to complete registration.</p>
              <button className="primary-button" type="submit" disabled={busy}>{busy ? "Verifying…" : "Verify email"}</button>
            </>
          )}
          {mode === "reset" && (
            <>
              <p>Enter your new password.</p>
              <label>New password<input required type="password" autoComplete="new-password" value={recoveryForm.password} onChange={(event) => setRecoveryForm({ ...recoveryForm, password: event.target.value })} minLength="12" maxLength="72" /></label>
              <label>Confirm new password<input required type="password" autoComplete="new-password" value={recoveryForm.confirmPassword} onChange={(event) => setRecoveryForm({ ...recoveryForm, confirmPassword: event.target.value })} /></label>
              {message && <div className="auth-message" role="alert">{message}</div>}
              <button className="primary-button" type="submit" disabled={busy}>{busy ? "Resetting…" : "Reset password"}</button>
            </>
          )}
          {mode === "email_change" && (
            <>
              <p>Confirm your new email address.</p>
              <button className="primary-button" type="submit" disabled={busy}>{busy ? "Confirming…" : "Confirm email change"}</button>
            </>
          )}
          <button className="auth-switch" type="button" onClick={onBackToLogin}>
            Back to sign in
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="auth-screen">
      <form className="auth-card" onSubmit={onSubmit}>
        <div className="brand-icon auth-mark"><Sparkles size={20} /></div>
        <h1>SmartSpend AI</h1>
        <p>Sign in to see your saved spending and income.</p>
        {mode === "register" && (
          <>
            <p className="signup-privacy-notice">Privacy notice before signup: By creating an account, you agree to our <a href="/privacy.html" target="_blank" rel="noopener noreferrer">Privacy Policy</a>.</p>
            <label>Your name<input required autoComplete="name" value={form.name} onChange={(event) => onChange({ ...form, name: event.target.value })} /></label>
            <label className="privacy-toggle"><input type="checkbox" required checked={form.privacyAgreed || false} onChange={(event) => onChange({ ...form, privacyAgreed: event.target.checked })} /><span>I agree to the Privacy Policy</span></label>
          </>
        )}
        <label>Email<input required type="email" autoComplete="email" value={form.email} onChange={(event) => onChange({ ...form, email: event.target.value })} /></label>
        <label>Password<input required type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} value={form.password} onChange={(event) => onChange({ ...form, password: event.target.value })} /></label>
        {mode === "login" && (
          <button className="auth-switch" type="button" onClick={() => {
            setRecoveryForm({ email: "", password: "", confirmPassword: "" });
            setRecoveryStep("request");
            onModeChange("reset");
          }}>
            Forgot password?
          </button>
        )}
        {message && <div className="auth-message" role="alert">{message}</div>}
        <button className="primary-button" type="submit" disabled={busy}>{busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}</button>
        <button className="auth-switch" type="button" onClick={() => onModeChange(mode === "login" ? "register" : "login")}>
          {mode === "login" ? "New here? Create an account" : "Already have an account? Sign in"}
        </button>
      </form>
    </div>
  );
}

export default AuthScreen;