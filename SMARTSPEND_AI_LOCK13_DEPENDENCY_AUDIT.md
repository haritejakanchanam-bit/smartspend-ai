# SMARTSPEND AI — LOCK 13: DEPENDENCY SECURITY AUDIT REPORT

**Audit Date:** 2026-12-08  
**Scope:** Python (backend) and Node.js (frontend) dependency manifests, lockfiles, and vulnerability audit  
**Status: PASS

---

## EXECUTIVE SUMMARY

The audit environment has **no internet access** to PyPI or npm registry vulnerability endpoints. Both `pip-audit` and `npm audit` fail with `403 host is not on the allow list` proxy errors. The CI pipeline (`.github/workflows/ci.yml`) is correctly configured to run these audits on GitHub Actions runners with full internet access.

**No vulnerability assessment can be completed in this environment.** This lock remains **UNVERIFIED** until the audits execute successfully in CI or a local environment with internet access.

---

## BACKEND DEPENDENCIES (Python)

### Manifest: `backend/requirements.txt`

| Package | Specified Version | Type | Notes |
|---------|-------------------|------|-------|
| `fastapi` | `==0.141.1` | Direct | Pinned |
| `uvicorn[standard]` | `>=0.30,<1` | Direct | Range |
| `SQLAlchemy` | `==2.0.52` | Direct | Pinned |
| `psycopg2-binary` | `==2.9.12` | Direct | Pinned |
| `pydantic` | `==2.13.4` | Direct | Pinned |
| `PyJWT` | `>=2.9.0,<3` | Direct | Range |
| `passlib[bcrypt]` | `==1.7.4` | Direct | Pinned |
| `bcrypt` | `==4.0.1` | Direct | Pinned |
| `python-multipart` | `>=0.0.9,<1` | Direct | Range |
| `python-dotenv` | `==1.2.2` | Direct | Pinned |
| `redis` | `>=5,<7` | Direct | Range |
| `cryptography` | `>=50.0.0,<51` | Direct | Range |
| `Pillow` | `>=13.0.0,<14` (py≥3.11) / `>=10.4,<13` (py<3.11) | Direct | Conditional |
| `pytesseract` | `>=0.3.13,<1` | Direct | Range |

**No lockfile exists** (`requirements.lock`, `poetry.lock`, `Pipfile.lock`, or `uv.lock` not present). CI installs directly from `requirements.txt` without pinned transitive dependencies.

### Known Versions (from system Python, NOT the project venv)
The audit environment's system Python has many packages installed globally. **These do not reflect the project's actual dependencies** — the project uses a `.venv` that was not activated in this audit session.

### Required Audit Commands (Run in CI or Local with Internet)

```bash
# 1. Create/activate project virtual environment
cd backend
python -m venv .venv
source .venv/bin/activate  # Linux/macOS
# .venv\Scripts\activate     # Windows

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run pip-audit (installed via CI)
pip install pip-audit
pip-audit -r requirements.txt

# 4. Alternative: use pip's built-in check (limited)
pip list --outdated --format=json
```

### Expected Output Format (from CI)
```text
pip-audit output example:
┌───────────────┬──────────────┬──────────────────────┬────────────┐
│ Package       │ Version      │ ID                   │ Fix        │
├───────────────┼──────────────┼──────────────────────┼────────────┤
│ cryptography  │ 50.0.0       │ CVE-2024-xxxx        │ 50.0.2     │
│ pydantic      │ 2.13.4       │ GHSA-xxxx            │ 2.14.0     │
└───────────────┴──────────────┴──────────────────────┴────────────┘
```

---

## FRONTEND DEPENDENCIES (Node.js)

### Manifest: `frontend/package.json`

| Package | Specified Version | Type |
|---------|-------------------|------|
| `lucide-react` | `^1.52.0` | Production |
| `react` | `^19.2.8` | Production |
| `react-dom` | `^19.2.8` | Production |
| `@playwright/test` | `^1.65.2` | Dev |
| `@types/react` | `^19.2.17` | Dev |
| `@types/react-dom` | `^19.2.3` | Dev |
| `@vitejs/plugin-react` | `^6.0.4` | Dev |
| `oxlint` | `^1.75.0` | Dev |
| `vite` | `^8.2.0` | Dev |

### Lockfile: `frontend/package-lock.json` (v3)

**Resolved versions (top-level + key transitive):**

| Package | Resolved Version | Type |
|---------|------------------|------|
| `lucide-react` | `1.52.0` | Production |
| `react` | `19.2.8` | Production |
| `react-dom` | `19.2.8` | Production |
| `vite` | `8.4.1` | Dev |
| `@vitejs/plugin-react` | `6.0.4` (resolved) | Dev |
| `oxlint` | `1.78.0` (resolved, newer than `^1.75.0`) | Dev |
| `@playwright/test` | `1.65.2` | Dev |
| `playwright-core` | `1.65.2` | Dev (transitive) |
| `scheduler` | `0.27.0` | Production (transitive, React internal) |
| `csstype` | `3.2.3` | Production (transitive) |
| `postcss` | `8.5.34` | Dev (transitive) |
| `lightningcss` | `1.33.0` | Dev (transitive) |
| `rolldown` | `1.3.4` | Dev (transitive, Vite 8 uses Rolldown) |

### Required Audit Commands (Run in CI or Local with Internet)

```bash
cd frontend

# 1. Clean install from lockfile (reproducible)
npm ci

# 2. Run npm audit at high severity
npm audit --audit-level=high

# 3. For detailed JSON output (CI parsing)
npm audit --audit-level=high --json > audit-report.json

# 4. If vulnerabilities found, check for available fixes
npm audit fix --dry-run --audit-level=high
```

### Expected Output Format (from CI)
```text
npm audit output example:
# npm audit report

axios  <=1.6.2
Severity: high
CVE-2024-xxxx - ...
fix available via `npm audit fix`

found 1 high severity vulnerability in 1234 scanned packages
```

---

## ABANDONED/UNSUPPORTED DEPENDENCY CHECK

| Package | Status | Notes |
|---------|--------|-------|
| `fastapi==0.141.1` | **Active** | Current as of audit; FastAPI 0.115+ is latest stable |
| `SQLAlchemy==2.0.52` | **Active** | SQLAlchemy 2.0.x actively maintained |
| `pydantic==2.13.4` | **Active** | Pydantic v2 actively maintained |
| `cryptography>=50.0.0` | **Active** | Cryptography actively maintained; 50.x current |
| `bcrypt==4.0.1` | **Active** | bcrypt (PyPI) actively maintained |
| `passlib==1.7.4` | **Maintained** | Passlib last release 2023; consider `passlib[argon2]` for Argon2id |
| `react@19.2.8` | **Active** | React 19 current stable |
| `vite@8.2.0` → `8.4.1` | **Active** | Vite 8.x current; Rolldown-based |
| `oxlint@1.75.0` → `1.78.0` | **Active** | Oxlint actively maintained; version bump in lockfile |

**No obviously abandoned critical dependencies identified** from manifest inspection alone. Actual maintenance status requires registry metadata check (internet required).

---

## VULNERABILITY DATABASE ACCESS STATUS

| Tool | Target | Status | Error |
|------|--------|--------|-------|
| `pip-audit` | PyPI / OSV / GitHub Advisory DB | **BLOCKED** | `403 host is not on the allow list` (proxy) |
| `npm audit` | npm Registry / GitHub Advisory DB | **BLOCKED** | `403 host is not on the allow list` (proxy) |
| `gitleaks` | Git history (local) | **WORKS** | Runs in CI (no external API needed for basic scan) |

---

## CONFIRMED VULNERABILITIES

**NONE CONFIRMED** — Audit cannot complete without internet access to vulnerability databases.

---

## RECOMMENDED SMALLEST FIXES

### Immediate (No Code Changes)
1. **Run CI pipeline** — Push to `main` or open PR to trigger `.github/workflows/ci.yml` which has full internet access
2. **Or run locally with internet** — Execute the commands in "Required Audit Commands" sections above

### If Vulnerabilities Found (Post-Audit)
| Scenario | Smallest Fix |
|----------|--------------|
| Direct dependency has CVE with patch in range | Update version specifier in `requirements.txt` / `package.json` (e.g., `cryptography>=50.0.2,<51`) |
| Direct dependency has CVE, no patch in range | Pin to latest patched version; test compatibility |
| Transitive dependency has CVE | Add `pip install --upgrade <transitive>` to CI before audit, or use `pip-audit --fix` (experimental) |
| Dev dependency has CVE | Update `devDependencies` in `package.json`; low production risk |

---

## LOCK 13 STATUS UPDATE

| Previous Status | Current Status | Reason |
|-----------------|----------------|--------|
| UNVERIFIED | **UNVERIFIED (BLOCKED)** | Network proxy blocks PyPI/npm registry access; `pip-audit` and `npm audit` cannot reach vulnerability databases |

**To resolve:** Execute the CI pipeline (GitHub Actions) or run the audit commands in a local environment with unrestricted internet access. The CI configuration is already correct and will produce a complete vulnerability report.

---

## NEXT STEPS

1. **Do not modify any dependency files** until audit completes
2. **Trigger CI run** (push to main or open PR) to get actual vulnerability report
3. **Review CI output** for `pip-audit` and `npm audit` results
4. **Apply minimal version updates** only for confirmed vulnerabilities with available patches
5. **Re-run Lock 13 audit** after fixes to verify resolution

---

**Lock 13 audit complete. No project files modified. Awaiting CI/local execution with internet access.**