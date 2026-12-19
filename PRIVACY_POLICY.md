# SmartSpend AI Privacy Policy (implementation draft)

**Status:** Product disclosure draft for owner and Indian privacy counsel review. This is not legal advice or a claim of DPDP compliance. **Effective notice version in code:** `2026-12-06-v1`.

## Information and purpose

SmartSpend processes account name and email for account access; password hashes for authentication; user-entered monthly income, income and expense records, categories, budgets and savings goals for personal finance tracking; and tax profile, income, deduction, payment, invoice and receipt OCR data for tax features. Privacy requests and consent choices are also stored. Financial descriptions and tax data can be sensitive in context. Do not enter bank credentials, PINs, OTPs, or unrelated identity documents.

## Processing and sharing

The current deployment plan uses Netlify for frontend delivery, Render for the API, and Neon for PostgreSQL. Their processing, locations, support access, subprocessors, and retention terms require owner review and appropriate agreements. The current code review found no external AI provider, advertising tracker, analytics SDK, or payment gateway. AI-style tips are derived in-app from the user's records. Receipt OCR is handled by the API and the code does not intentionally persist the uploaded image; hosting/runtime handling must still be verified. API requests use HTTPS in production configuration.

## Choices and rights

Essential processing is needed to provide the account and requested finance features. Signup requires acknowledgement of the notice, not optional analytics consent. Optional analytics are not active; the Privacy Centre records a choice but does not enable tracking. You can review that history and withdraw the choice there. Signed-in users can inspect a data inventory, export JSON or transaction CSV, correct name/monthly-income settings, submit a correction request or grievance, and permanently delete their application account after password confirmation. Email correction requires a verified flow not yet implemented. Erasure does not purge provider backups instantly; see the retention policy. Requests are recorded but no staffed inbox or automatic operator alert currently exists.

## Security, retention, and contact

Passwords are stored as hashes; browser API sessions use an expiring HttpOnly cookie in production, exact-origin credentialed CORS, CSRF checks for browser mutations, and user-scoped queries. A same-origin XSS could still perform actions while a user is signed in. The Privacy Centre and this policy are product controls, not a guarantee against all compromise. Provider encryption, access controls, backup retention, incident monitoring, and processor contracts need verification. There is no approved retention schedule yet; the detailed provisional schedule and unresolved decisions are in `DATA_RETENTION_POLICY.md`.

No business entity, privacy email, postal address, or Data Protection Officer details were supplied. The application reads `PRIVACY_CONTACT_EMAIL` from server configuration and displays no fabricated contact if absent. The owner must configure and monitor a real contact before public launch.

The Data Protection Act and Rules have phased commencement; confirm current Gazette notifications, corrigenda, applicable obligations, and deadlines with qualified counsel before launch. See `DPDP_COMPLIANCE_STATUS.md`.
