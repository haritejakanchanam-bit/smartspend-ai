# DPDP implementation status (not certification)

**Assessment date:** 6 December 2026. This is a technical gap assessment, not legal advice, a compliance opinion, or certification. Applicability and role (Data Fiduciary/processor) must be determined by the actual service operator and counsel.

## Current legal timeline to verify

The Ministry of Electronics and Information Technology published the DPDP Rules, 2025 on 14 November 2025, with staged commencement. The final Rules provide that Rules 1, 2 and 17–21 commence on publication; Rule 4 after one year; and Rules 3, 5–16, 22 and 23 after eighteen months. The commencement notification for the Act also phases sections, including many substantive obligations after eighteen months. MeitY lists a corrigendum dated 16 December 2025. Confirm the exact consolidated text and later notifications before relying on this summary. Sources: [official Rules Gazette](https://www.meity.gov.in/static/uploads/2025/11/53450e6e5dc0bfa85ebd78686cadad39.pdf), [commencement notification](https://www.meity.gov.in/static/uploads/2025/11/c56ceae6c383460ca69577428d36828b.pdf), [MeitY legislation page including corrigendum](https://www.meity.gov.in/documents/act-and-policies/digital-personal-data-protection-rules-2025-gDOxUjMtQWa?pageTitle=Digital-Personal-Data-Protection-Rules-2025%3B).

## Implemented in this repository

- Signup presents a versioned privacy notice before collecting account fields and records acknowledgement separately from optional choices.
- Authenticated Privacy Centre APIs support scoped inventory, JSON/CSV export, profile correction, optional analytics choice/withdrawal history, privacy request creation/history/cancellation, and password-confirmed account deletion. Explicit privacy operators can move requests through constrained status transitions with public messages and private notes.
- Recovery and verification use single-use, expiring token hashes. A configured Fernet key encrypts notifications in the transactional outbox; SMTP is processed by a separate bounded worker. Signup does not silently verify addresses, and existing users are not blocked from login.
- A staging-only, dry-run retention command is restricted to aged auth-token and delivered-notification rows after explicitly approved age settings; financial, tax, consent and privacy-request data are excluded.
- New consent and privacy-request tables use additive migration `backend/migrations/007_privacy_controls.sql`; empty-database bootstrap includes the models.
- API security headers and no-store on protected/API responses; policy and terms drafts, Netlify response headers, and blank server-side contact setting.
- Session-bound short-lived CSRF tokens are returned with no-store and held in frontend memory; host-only HttpOnly cookies are preserved.
- Exact HTTPS CORS validation, shared Redis rate limits in staging/production, generic duplicate-signup responses, and a staging-only checksummed migration runner are implemented locally.
- Tests cover account separation, unauthenticated access, export, consent history, correction, CSV formula injection and account deletion.

## Gaps requiring action before a real public launch

1. Obtain counsel review of notice, legal basis, rights/grievance handling, age/guardian questions, terms, and the applicable phased Rules and corrigendum.
2. Name the legal entity and configure a real, monitored privacy/grievance contact. Establish staffed coverage, response timelines, identity checks, escalation and completion communications. SMTP and outbox scheduling are not configured or externally tested.
3. Approve actual retention periods and exceptions, backup deletion propagation, processor contracts, hosting regions, subprocessor list, provider logs and breach procedures.
4. Deploy and apply migration 007 only after a verified backup and staging rehearsal; migration has not been applied to production.
5. Verify provider encryption at rest/in transit, TLS settings, least-privilege DB access, backups and restoration; application-level encryption is not implemented.
6. Verify password recovery and email verification with a real staging mail provider, including delivery, expiry and resend behavior. Email-change workflow and MFA are not implemented. Cookie sessions reduce token theft from JavaScript, but a successful XSS can still perform authenticated actions.
7. Configure Redis and verify its production outage policy; security-event monitoring and suspicious-access alerting without financial content are not implemented.
8. Verify OCR image handling in the deployed runtime, dependency vulnerabilities, browser CSP, account isolation across every feature, and live signup/login/deletion flows in staging.
9. Analytics consent is currently only recorded; no analytics activates. Keep it that way unless a separately reviewed implementation is added.

**Readiness:** these are local technical controls. The system is not production-ready or legally certified until the operational, legal, deployment, and verification gaps above are resolved.
