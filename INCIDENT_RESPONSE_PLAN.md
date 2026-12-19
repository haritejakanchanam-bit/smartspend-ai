# Security and personal-data incident response

This is an operational template. The service owner must name responders, provide a monitored contact, and rehearse it before launch. Do not notify regulators or affected people based on unverified assumptions.

## 1. Detect and contain

Record report time, reporter, affected service, suspected data types, and evidence location without copying financial payloads into chat/tickets. Preserve relevant provider logs. Revoke compromised credentials/tokens, restrict affected API/DB access, disable a compromised integration, and isolate affected deployments when needed. Keep a timeline.

## 2. Assess and classify

Incident lead assigns severity based on confidentiality, integrity, availability, number of users, financial/tax sensitivity, ongoing access, and recovery confidence. Security/engineering identifies attack path, start/end time, affected accounts and records, exfiltration evidence, processors, and containment. Legal/privacy lead assesses applicable DPDP/contractual duties and notices using then-current Gazette text.

## 3. Recover safely

Patch the cause, rotate secrets, invalidate sessions where needed, verify least privilege, restore only from known-good backups, and run account-isolation and integrity checks. Preserve forensic evidence under restricted access. Do not use a restore that overwrites newer user data without an approved recovery decision.

## 4. Notification decision

The authorized owner and counsel determine notification recipients, content, timing, and regulator process from verified facts and current law. The final DPDP Rules include staged breach-notification requirements; Rule 7 describes notice to affected Data Principals without delay and Board notice without delay with detailed information within 72 hours, subject to its commencement and current text. Confirm applicability and any later amendment/corrigendum before action. No automated notification is sent by this application.

## 5. Close and learn

Track remediation owner/due date, root cause, scope, user impact, recovery, communication decisions, and evidence of closure. Review lessons within 10 business days. Store incident records with access controls and an approved retention period; do not include passwords, tokens, or unnecessary transaction/tax details.

## Required contacts and readiness

Before public launch, populate an internal responder roster, legal/privacy contact, hosting provider escalation contacts, backup owner, and authorized notification decision maker. Exercise the plan and confirm provider log access and backup restoration.

## Account recovery and privacy operations

Reset/verification links are single-use and time-limited; password reset invalidates issued sessions by incrementing the account token version. If an email provider, outbox key, or SMTP credential is suspected compromised, pause the worker, rotate credentials and keys under a documented plan, inspect aggregate outbox state, and revoke sessions where warranted. Never copy token links or message payloads into tickets. Review privacy-request history for actor/status evidence without exposing unrelated financial records. Automated security alerts and an on-call roster are not configured by this repository.

## Account recovery and privacy operations

Reset/verification links are single-use and time-limited; password reset invalidates issued sessions by incrementing the account token version. If an email provider, outbox key, or SMTP credential is suspected compromised, pause the worker, rotate credentials and keys under a documented plan, inspect aggregate outbox state, and revoke sessions where warranted. Never copy token links or message payloads into tickets. Review privacy-request history for actor/status evidence without exposing unrelated financial records. Automated security alerts and an on-call roster are not configured by this repository.
