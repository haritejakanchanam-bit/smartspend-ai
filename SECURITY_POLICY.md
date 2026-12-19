# SmartSpend AI security policy

## Current technical controls

- FastAPI signed JWT sessions are held in Secure/HttpOnly cookies in production. Browser mutations require a matching double-submit CSRF cookie/header and an exact configured Origin. Production disables legacy Bearer authentication by default (`ALLOW_LEGACY_BEARER_AUTH=false`); it can be explicitly enabled for a short client migration, but should remain off for browser use. Login no longer returns a JWT in JSON.
- PostgreSQL configuration supports TLS in production, CORS origins are configurable, and the public web frontend is designed for HTTPS hosting.
- Tax receipt OCR is constrained by image type/size/pixel checks in application code. Avoid entering bank passwords, PINs or OTPs.
- API response headers include browser security controls and protected responses use no-store. Netlify headers provide CSP and transport controls.
- Tests cover privacy API authorization and user-scoped data export/deletion.

## Known limitations / required controls

- A successful same-origin XSS can still perform actions as the current user even though it cannot read the HttpOnly session cookie. React escapes ordinary text by default and no `dangerouslySetInnerHTML` or `innerHTML` use was found in the frontend source; keep CSP strict and review dependencies and future HTML rendering.
- Production cookies use `SameSite=None; Secure` because the default Netlify and Render hosts are cross-site. Browser third-party-cookie restrictions may block them; use frontend/API custom subdomains under the same registrable domain (such as `app.example.com` and `api.example.com`) and exact CORS origins for dependable browser support.
- There is no refresh-token flow. Sessions expire after `JWT_ACCESS_TOKEN_MINUTES` (currently 60 minutes) and users must sign in again. Logout increments the user's token version and invalidates all issued sessions for that account.
- Shared Redis rate limits are required in staging/production and fail closed when unavailable. Recovery requests and confirmation attempts use per-IP and per-identity limits. Proxy identity remains based on the ASGI peer unless a trusted-proxy boundary is explicitly configured and verified.
- No centralized security audit/event pipeline, anomaly detection, operator alerting, or on-call response is configured. Do not log passwords, tokens, tax documents, transaction descriptions or request bodies.
- Database/provider encryption, backup restoration, secret rotation, least-privilege, patch monitoring, dependency scanning and intrusion alerts require deployment-side verification.
- Password reset and email verification use one-time expiring tokens stored as SHA-256 hashes. Reset increments the token version to invalidate sessions. Links place tokens in URL fragments; outbox payloads are encrypted. SMTP, sender, frontend URL, outbox key, and worker scheduling must be configured and externally tested before use.
- Privacy request history and status changes are role-gated by an explicit `is_privacy_admin` flag. No default staff account exists. The staging-only role bootstrap requires an existing verified user, typed database name, and confirmation. Staff coverage and monitoring remain operational requirements.
- MFA is not implemented. A complete TOTP/passkey design, encrypted authenticator secrets, single-use recovery codes, throttling, step-up checks, and recovery review are required before claiming MFA. Email address changes are not implemented.
- Application-level encryption of financial fields is not implemented. Evaluate threat model and key management with counsel/security owner.
- The code does not itself guarantee 24/7 availability or breach notification.

## Operational rules

Keep credentials in hosting secret stores, never frontend variables or Git. Restrict DB network access and roles. Require reviewed, additive migrations and backups before schema/data changes. Patch dependencies, review access, and test account isolation. Report incidents using `INCIDENT_RESPONSE_PLAN.md`. Never claim certification based on these controls alone.
