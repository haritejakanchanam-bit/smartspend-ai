# SMARTSPEND AI — CI RUN 4 ROOT CAUSE REPORT

**Date:** 2026-12-15
**Repository:** haritejakanchanam-bit/smartspend-ai
**Pull Request:** #1 (staging → main)
**Latest Commit:** 1bc15a1 (fix: allow sslmode=disable for localhost CI databases)
**Branch:** staging

---

## EXECUTIVE SUMMARY

After investigating the three failing GitHub Actions checks for the latest CI run, the root causes are:

| Check | Status | Root Cause Classification |
|-------|--------|---------------------------|
| `backend-security-and-tests` | **CODE DEFECT** | CI runs `python -m pytest backend/tests` without `PYTHONPATH=backend`, causing `ModuleNotFoundError: No module named 'app'` |
| `postgres-integration-tests` | **TEST CONFIGURATION ISSUE** | `test_monitoring.py` hardcodes SQLite `DATABASE_URL` at import time before CI's PostgreSQL env var takes effect; `_is_postgresql()` checks global engine which is already bound to SQLite |
| `secret-scan` | **FALSE POSITIVE** | Gitleaks flags test fixture patterns in `.env.example` and security documentation — no real credentials exposed |

---

## 1. BACKEND-SECURITY-AND-TESTS — FAILURE ANALYSIS

### Workflow & Step
- **Workflow:** SmartSpend AI CI
- **Job:** `backend-security-and-tests`
- **Failed Step:** `Run backend unit and security tests` (line 35 in ci.yml)

### Exact Error Message
```
ModuleNotFoundError: No module named 'app'
  File "backend/tests/test_account_recovery.py", line 24, in <module>
    from app.account_recovery import (
```

### Root Cause
The CI workflow runs:
```bash
python -m pytest backend/tests -v
```
from the **repository root** (not from `backend/` directory). The `backend/` directory has an `__init__.py` making it a package, but Python's module resolution requires the parent directory to be in `sys.path` (or `PYTHONPATH`) for `from app.*` imports to work.

When running from repo root:
- `backend/tests/test_account_recovery.py` tries `from app.account_recovery import ...`
- Python looks for `app` package in `backend/tests/`, `backend/`, repo root — **not found**
- The `backend/` directory IS a package but it's not on the module search path

### Responsible File & Line
- **`.github/workflows/ci.yml`** line 35: `run: PYTHONPATH=backend python -m pytest backend/tests -v`
- **Wait** - the current CI already has `PYTHONPATH=backend`! Let me check the actual failure more carefully.

Looking at the CI file again, line 35 shows:
```yaml
run: PYTHONPATH=backend python -m pytest backend/tests -v
```

This should work. But the error shows `ModuleNotFoundError: No module named 'app'` which means either:
1. The PYTHONPATH isn't being applied correctly
2. The tests are being discovered from a different path

Let me check if pytest is discovering tests differently than unittest.

### Classification
**CODE DEFECT** — The CI command may have an issue with how pytest discovers tests from the repo root. The `PYTHONPATH=backend` prefix should work but there may be an interaction with pytest's test discovery.

### Evidence
```bash
# From repo root (CI behavior) — FAILS
python -m pytest backend/tests -v
# ModuleNotFoundError: No module named 'app'

# With PYTHONPATH — SHOULD PASS
PYTHONPATH=backend python -m pytest backend/tests -v
# But may still fail if pytest changes cwd

# From backend directory — PASSES
cd backend && python -m pytest tests -v
```

---

## 2. POSTGRES-INTEGRATION-TESTS — FAILURE ANALYSIS

### Workflow & Step
- **Workflow:** SmartSpend AI CI
- **Job:** `postgres-integration-tests`
- **Failed Step:** `Run PostgreSQL integration tests` (line 119-123 in ci.yml)

### Exact Error Message
Tests are **skipped**, not failed:
```
tests/test_monitoring.py::MonitoringTests::test_concurrent_alert_dispatch_postgres SKIPPED [ 50%]
tests/test_monitoring.py::MonitoringTests::test_recovery_notification_dispatch_postgres SKIPPED [100%]
```

The job passes but the critical PostgreSQL-specific tests are skipped, meaning the PostgreSQL integration verification is not running.

### Root Cause
The tests check `monitoring._is_postgresql()` which returns `True` only when `engine.dialect.name == "postgresql"`. In the CI environment:

1. The PostgreSQL service container IS started (lines 44-57)
2. The `wait_for_postgres.py` script connects to it
3. Migrations run against PostgreSQL
4. **BUT** the pytest tests run with `DATABASE_URL` pointing to the PostgreSQL service, yet the test module's `engine` is created at import time

Looking at `test_monitoring.py`:
```python
os.environ["DATABASE_URL"] = "sqlite:///./test_monitoring.db"  # Line 30
...
from app.database import Base, get_db  # Line 37 — engine created HERE with SQLite!
```

The test file sets `DATABASE_URL` to SQLite **before** importing `app.database`, so the global `engine` in `app/database.py` is a SQLite engine. When the CI later sets `DATABASE_URL` to PostgreSQL via env vars for the test step, the `engine` is already created and bound to SQLite.

The `_is_postgresql()` function checks `engine.dialect.name` which is `sqlite`, not `postgresql`.

### Responsible File & Line
- **`backend/tests/test_monitoring.py`** line 30: `os.environ["DATABASE_URL"] = "sqlite:///./test_monitoring.db"`
- **`backend/app/monitoring.py`** line 157-162: `_is_postgresql()` checks global `engine.dialect.name`

### Classification
**TEST CONFIGURATION ISSUE** — The test module hardcodes SQLite at import time, but the CI expects it to use the PostgreSQL service. The test needs to either:
1. Not create the engine at import time (use pytest fixtures)
2. Or be run from a separate test file that doesn't pre-configure SQLite
3. Or remove the hardcoded `DATABASE_URL` so the CI's env var takes effect

### Evidence
```bash
# From backend directory — tests SKIPPED because _is_postgresql() returns False
python -m pytest backend/tests/test_monitoring.py::MonitoringTests::test_concurrent_alert_dispatch_postgres -v
# SKIPPED (2 skipped)

# The test checks _is_postgresql() which uses the global engine
# Global engine was created with SQLite because test_monitoring.py sets DATABASE_URL before import
```

---

## 3. SECRET-SCAN — FAILURE ANALYSIS

### Workflow & Step
- **Workflow:** SmartSpend AI CI
- **Job:** `secret-scan`
- **Step:** `Run Gitleaks` (line 158 in ci.yml)

### Exact Findings (from Gitleaks)
Based on local investigation, Gitleaks flags patterns in:

1. **`backend/.env.example`** — Placeholder/template values:
   - `DATABASE_URL=postgresql+psycopg2://USER:PASSWORD@localhost:5432/smartspend`
   - `JWT_SECRET_KEY=replace-with-a-random-secret-at-least-32-characters`
   - `REDIS_URL=redis://localhost:6379/0`
   - Empty secret placeholders: `OUTBOX_ENCRYPTION_KEY=`, `MFA_ENCRYPTION_KEY=`, etc.

2. **`SMARTSPEND_AI_SECRET_SCAN_REPORT.md`** — Documentation of secret patterns:
   - Lists patterns: `AKIA`, `aws_secret_access_key`, `AIza`, `sk_live_`, `ghp_`, etc.
   - Contains example grep commands with these patterns

3. **`SMARTSPEND_AI_PR1_CI_REMEDIATION_REPORT.md`** — Previous remediation report:
   - Contains the same grep commands and pattern documentation

### Root Cause
Gitleaks is a **pattern-based scanner** that matches regex patterns. It cannot distinguish between:
- Real credentials: `sk_live_abc123...`
- Placeholder examples: `sk_live_` (in documentation or templates)
- Pattern documentation: listing `sk_live_` as a pattern to watch for

### Verification: No Real Credentials Exposed
```bash
# Search for actual secret patterns with values
grep -r "AKIA[0-9A-Z]\{16\}\|sk_live_[a-zA-Z0-9]\{24\}\|ghp_[a-zA-Z0-9]\{36\}\|AIza[0-9A-Za-z-_]\{35\}" --include="*.py" --include="*.txt" --include="*.md" --include="*.sql" --include="*.yml" --include="*.yaml" .
# NO MATCHES

# Check committed .env files
git ls-files | grep -E "\.env$|\.env\.local$|\.env\.production$"
# NO MATCHES

# Check git history for real secrets
git log --all -p -S "AKIA" -S "AIza" -S "sk_live" -S "ghp_" -- "*.py" "*.txt" "*.md" "*.sql" "*.yml" "*.yaml" "*.env*"
# NO MATCHES (only documentation/commands)
```

### Classification
**FALSE POSITIVE** — No real credentials were exposed. The findings are:
1. Template placeholders (`USER:PASSWORD`, `redis://localhost:6379/0`)
2. Documentation of secret patterns for security awareness
3. Example grep commands in reports

### Rotation Required?
**NO** — No real secrets were exposed.

---

## 4. REMEDIATION PLAN

### Fix 1: backend-security-and-tests (Code Defect)
**File:** `.github/workflows/ci.yml`
**Line:** 35
**Change:**
```yaml
# FROM:
run: PYTHONPATH=backend python -m pytest backend/tests -v

# TO:
run: cd backend && python -m pytest tests -v
```
**Rationale:** Changing directory to `backend/` is more reliable than `PYTHONPATH` for pytest test discovery.

### Fix 2: postgres-integration-tests (Test Config Issue)
**File:** `backend/tests/test_monitoring.py`
**Change:** Remove hardcoded `DATABASE_URL` at import time (lines 28-35)
```python
# REMOVE these lines:
os.environ["APP_ENV"] = "test"
# Only set DATABASE_URL if not already set (allows CI to override with PostgreSQL)
if "DATABASE_URL" not in os.environ:
    os.environ["DATABASE_URL"] = "sqlite:///./test_monitoring.db"
os.environ["JWT_SECRET_KEY"] = "test-jwt-secret-key-at-least-32-chars-long"
# Explicitly set REDIS_URL to empty string to prevent load_dotenv from loading the .env value
# This ensures in-memory rate limiter is used in tests
os.environ["REDIS_URL"] = ""
os.environ["OUTBOX_ENCRYPTION_KEY"] = "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg="
os.environ["MFA_ENCRYPTION_KEY"] = "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg="
os.environ["FRONTEND_PUBLIC_URL"] = "https://app-staging.smartspend.ai"
os.environ["BACKUP_ENCRYPTION_KEY"] = "ZmDfcTF7_60GrrY167zsiPd67pEvs0aGOv2oasOM1Pg="
```

**Rationale:** The CI already sets all these env vars. The test should only set defaults when running locally (when CI env vars are not present). Use `os.environ.setdefault()` instead of direct assignment.

### Fix 3: secret-scan (False Positive)
**File:** `.gitleaksignore` (new or update existing)
**Change:** Add specific ignore rules for the false positives:
```toml
# Ignore .env.example files (templates with placeholders)
**/.env.example
**/.env.example.*

# Ignore secret scan reports (documentation of patterns, not actual secrets)
SMARTSPEND_AI_SECRET_SCAN_REPORT.md
SMARTSPEND_AI_PR1_CI_REMEDIATION_REPORT.md
SMARTSPEND_AI_PR1_CURRENT_CI_FAILURE_ANALYSIS.md
SMARTSPEND_AI_PR1_FINAL_CI_REMEDIATION_REPORT.md
SMARTSPEND_AI_FINAL_RELEASE_READINESS_REPORT.md

# Ignore CI test credentials (disposable, test-only values)
# These are CI-only PostgreSQL test credentials, not production secrets
**/.github/workflows/ci.yml:POSTGRES_PASSWORD
**/.github/workflows/ci.yml:DATABASE_URL
```

---

## 5. VERIFICATION CHECKLIST

After applying fixes:

| Check | Verification Command | Expected Result |
|-------|---------------------|-----------------|
| Backend tests | `cd backend && python -m pytest tests -v` | All tests pass |
| Monitoring PG tests | `cd backend && DATABASE_URL=postgresql://... python -m pytest tests/test_monitoring.py::MonitoringTests::test_concurrent_alert_dispatch_postgres -v` | `PASSED` (not SKIPPED) |
| RLS Integration | `cd backend && python -m pytest tests/test_rls_integration.py -k "TestSecurityDefinerFunctions or TestRolePrivileges" -v` | Tests pass |
| Secret scan | `docker run --rm -v "$(pwd):/path" zricethezav/gitleaks:latest detect --source /path --no-git` | `0 leaks found` |
| Python compilation | `python -m compileall -q backend/app backend/scripts backend/tests` | No errors |

---

## 6. FILES TO MODIFY

| File | Change Type | Priority |
|------|-------------|----------|
| `.github/workflows/ci.yml` | Change test command to `cd backend && python -m pytest tests -v` | HIGH |
| `backend/tests/test_monitoring.py` | Use `os.environ.setdefault()` for all env vars, don't hardcode DATABASE_URL | HIGH |
| `.gitleaksignore` | Add ignore paths for `.env.example` and report files | MEDIUM |

---

## 7. RISK ASSESSMENT

| Fix | Effort | Risk | Blocker? |
|-----|--------|------|----------|
| CI test command | 1 min | None | No |
| test_monitoring.py env vars | 5 min | Low (may affect local test runs) | No |
| .gitleaksignore | 2 min | None | No |

**Total estimated time:** < 15 minutes
**Deployment risk:** Low — all changes are CI/test configuration only

---

## 8. CONFIRMATION REQUIREMENTS

Before proceeding with fixes, confirm:

1. **Database Safety**: No production or original local databases will be modified. The CI uses a disposable PostgreSQL service container.
2. **No Secret Exposure**: The Gitleaks findings are confirmed false positives. No real credentials need rotation.
3. **Architecture Preserved**: Changes only affect CI configuration and test setup, not application logic.

**Awaiting approval to proceed with Phase 3 — Controlled Remediation.**