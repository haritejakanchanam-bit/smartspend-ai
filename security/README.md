# Security Tooling for SmartSpend AI

This directory contains security scanning scripts and reports.

## Structure

```
security/
├── README.md           # This file
├── reports/            # ZAP scan reports (gitignored)
│   └── .gitkeep
└── scripts/            # Security scan scripts
    └── zap-baseline-scan.sh
```

## OWASP ZAP Baseline Scan

**Script**: `scripts/zap-baseline-scan.sh`

**Prerequisites**:
- Docker installed and running
- SmartSpend AI running locally:
  - Frontend: `cd frontend && npm run dev` (port 5173)
  - Backend: `cd backend && uvicorn app.main:app --reload` (port 8000)

**Usage**:
```bash
# Run against local frontend (default)
./scripts/zap-baseline-scan.sh

# Run against specific target
TARGET_URL=http://localhost:5173 ./scripts/zap-baseline-scan.sh

# Run against backend API
TARGET_URL=http://localhost:8000 ./scripts/zap-baseline-scan.sh
```

**Reports**: Saved to `security/reports/` as HTML and JSON (gitignored)

**Exit codes**:
- `0` = No high-risk findings
- `1` = Warnings (low/medium)
- `2` = High-risk findings found
- `3` = Scan failed

## SafeLine WAF

**Documentation**: `docs/safeline-setup.md`

Instructions for deploying SafeLine WAF on a Linux staging server. No installation performed here.

## MobSF (Mobile Security Framework)

**Status**: Not applicable — SmartSpend AI is a web-only application (React + FastAPI). No Android/iOS apps to scan.

---

*Generated: 2026-12-10*
