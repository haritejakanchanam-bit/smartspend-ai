# Personal data inventory

Inventory based on current repository models/routes, 6 December 2026. Hosting/provider-side copies and logs require separate confirmation.

| Data | Location | Purpose | Access / sharing |
|---|---|---|---|
| Name, email, password hash, monthly-income setting, token version | `users` PostgreSQL table | Account, authentication, dashboard | Account owner; API and database operators; hosted DB/API providers |
| Expense/income amount, category, date, description | `expenses`, `income_transactions`, `categories` | User-entered finance tracking, totals and reports | Account owner; API and DB; no external AI transfer found |
| Budgets, savings goals | `budgets`, `user_savings_goals` | User planning features | Account owner; API and DB |
| Tax profile, income, deductions, payments, GST invoice/receipt fields and OCR output | tax tables; receipt uploaded to OCR endpoint | User-requested tax/GST features | Account owner; API and DB; OCR image not intentionally persisted by application code |
| Notice acknowledgements and optional analytics choices | `consent_events` | Record privacy choices | Account owner and API/DB operators |
| Privacy request text, status, timestamps | `privacy_requests` | Correctness/grievance workflow | Account owner and service operator; deletion anonymizes text and detaches user |
| IP/network and request metadata | Hosting/runtime and process-local auth limiter may observe IP | Transport, abuse prevention, diagnostics | Netlify/Render/Neon and runtime; exact provider retention unverified |
| Browser session cookie | HttpOnly, Secure in production, host-only; expires with JWT | Authenticated API calls | Sent to API by browser; inaccessible to frontend JavaScript. Same-origin XSS can still issue actions while a user is signed in. |

No phone number, UPI PIN, card/bank password, OTP, marketing profile, analytics SDK, payment gateway, or external AI service was found in current code. Do not infer provider-side absence without checking dashboards and contracts. See `DATA_RETENTION_POLICY.md` for unresolved duration controls.
