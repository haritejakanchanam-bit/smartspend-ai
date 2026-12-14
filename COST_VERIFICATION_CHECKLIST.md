# SmartSpend AI Cost Verification Checklist and Reporting Template

**Purpose**: Account-owner verification of ₹0/month operational cost target.
**Frequency**: Monthly (recommended) / Quarterly (minimum)
**Status**: TEMPLATE — Fill in with actual provider-reported data when admin access available.

---

## 1. Verification Prerequisites

| Requirement | Status | Notes |
|---|---|---|
| GitHub Organization Admin access | ⬜ Not available | Required for Actions minutes |
| Render account owner access | ⬜ Not available | Required for compute hours |
| Netlify team owner access | ⬜ Not available | Required for bandwidth/build minutes |
| Supabase project owner access | ⬜ Not available | Required for DB size, file storage |
| Upstash account owner access | ⬜ Not available | Required for Redis commands/storage |
| Cloudflare account owner access | ⬜ Not available | Required for R2 storage/operations |
| Resend account owner access | ⬜ Not available | Required for email volume |

> **Important**: Without admin/owner access to these services, actual billing **cannot** be verified. This checklist documents what WOULD need to be checked when access is granted.

---

## 2. Monthly Cost Verification Report Template

### Report Metadata
- **Report Period**: YYYY-MM-DD to YYYY-MM-DD
- **Report Date**: YYYY-MM-DD
- **Prepared By**: [Name/Role]
- **Access Level**: [Full admin / Partial / No access]

---

### 2.1 GitHub Actions

| Metric | Free Tier Limit | Current Month Usage | Provider-Reported | Status |
|---|---|---|---|---|
| Linux runner minutes (private repo) | 2,000 min | [ ] min | [ ] min | ⬜ Within / ⬜ Over / ⬜ Unknown |
| macOS runner minutes | 0 min (not free) | [ ] min | [ ] min | ⬜ N/A |
| Windows runner minutes | 0 min (not free) | [ ] min | [ ] min | ⬜ N/A |
| Storage (GB-months) | 500 MB | [ ] GB | [ ] GB | ⬜ Within / ⬜ Over / ⬜ Unknown |

**Verification Steps**:
1. Go to: GitHub → Organization Settings → Billing → Actions
2. Record "Minutes used this month" and "Minutes included"
3. Check for any overage charges
4. Compare to projected: CI (~300 min) + Backup (~24 min) + Monitoring (~720 min) + Outbox (~720 min) = ~1,764 min

**Warning Threshold**: 1,600 min/month (80%)

---

### 2.2 Render Web Service

| Metric | Free Tier Limit | Current Month Usage | Provider-Reported | Status |
|---|---|---|---|---|
| Compute hours | 750 hrs | [ ] hrs | [ ] hrs | ⬜ Within / ⬜ Over / ⬜ Unknown |
| Bandwidth | Unmetered | [ ] GB | [ ] GB | ⬜ N/A |
| Custom domains | 0 (paid only) | [ ] | [ ] | ⬜ N/A |

**Verification Steps**:
1. Go to: Render Dashboard → Service → Usage
2. Record "Hours used this month" 
3. Check if service spun down appropriately (should spin down after 15 min idle)
4. Monitoring workflow pings hourly — this INTENTIONALLY keeps service warm

**Warning Threshold**: 600 hrs/month (80%)

---

### 2.3 Netlify

| Metric | Free Tier Limit | Current Month Usage | Provider-Reported | Status |
|---|---|---|---|---|
| Bandwidth | 100 GB | [ ] GB | [ ] GB | ⬜ Within / ⬜ Over / ⬜ Unknown |
| Build minutes | 300 min | [ ] min | [ ] min | ⬜ Within / ⬜ Over / ⬜ Unknown |
| Functions | 125k invocations | [ ] | [ ] | ⬜ N/A |
| Form submissions | 100 | [ ] | [ ] | ⬜ N/A |

**Verification Steps**:
1. Go to: Netlify → Team Settings → Usage
2. Record bandwidth and build minutes
3. Frontend is static — bandwidth should be minimal (<5 GB)

**Warning Threshold**: 80 GB/month (80%)

---

### 2.4 Supabase PostgreSQL

| Metric | Free Tier Limit | Current Month Usage | Provider-Reported | Status |
|---|---|---|---|---|
| Database size | 500 MB | [ ] MB | [ ] MB | ⬜ Within / ⬜ Over / ⬜ Unknown |
| File storage | 1 GB | [ ] MB | [ ] MB | ⬜ Within / ⬜ Over / ⬜ Unknown |
| Bandwidth | Not metered separately | [ ] GB | [ ] GB | ⬜ N/A |
| Projects | 1 active | [ ] | [ ] | ⬜ Within / ⬜ Over / ⬜ Unknown |

**Verification Steps**:
1. Go to: Supabase Dashboard → Project → Settings → Database
2. Record "Database size" 
3. Check if project paused due to inactivity (7 days no connections)
4. Monitoring workflow runs hourly — should prevent pause

**Warning Threshold**: 400 MB (80%)

---

### 2.5 Upstash Redis

| Metric | Free Tier Limit | Current Month Usage | Provider-Reported | Status |
|---|---|---|---|---|
| Commands per day | 10,000 | [ ] /day | [ ] /day | ⬜ Within / ⬜ Over / ⬜ Unknown |
| Storage | 256 MB | [ ] MB | [ ] MB | ⬜ Within / ⬜ Over / ⬜ Unknown |
| Databases | 1 | [ ] | [ ] | ⬜ Within / ⬜ Over / ⬜ Unknown |

**Verification Steps**:
1. Go to: Upstash Console → Database → Metrics
2. Record daily command count (rate limiting + alert deduplication)
3. Projected: ~5,000 commands/day (50% headroom)

**Warning Threshold**: 8,000 commands/day (80%)

---

### 2.6 Cloudflare R2

| Metric | Free Tier Limit | Current Month Usage | Provider-Reported | Status |
|---|---|---|---|---|
| Storage | 10 GB | [ ] GB | [ ] GB | ⬜ Within / ⬜ Over / ⬜ Unknown |
| Class A operations (write/list) | 1,000,000 | [ ] | [ ] | ⬜ Within / ⬜ Over / ⬜ Unknown |
| Class B operations (read/head) | 10,000,000 | [ ] | [ ] | ⬜ Within / ⬜ Over / ⬜ Unknown |
| Egress | Free | [ ] GB | [ ] GB | ⬜ N/A |

**Verification Steps**:
1. Go to: Cloudflare Dashboard → R2 → Usage
2. Record storage and operation counts
3. Weekly backups: ~13 files/month × ~100 MB = ~1.3 GB
4. Class A: ~100/month, Class B: ~500/month (well within limits)

**Warning Threshold**: 8 GB storage (80%)

---

### 2.7 Resend Email

| Metric | Free Tier Limit | Current Month Usage | Provider-Reported | Status |
|---|---|---|---|---|
| Emails sent | 3,000 | [ ] | [ ] | ⬜ Within / ⬜ Over / ⬜ Unknown |
| Domains | 1 | [ ] | [ ] | ⬜ Within / ⬜ Over / ⬜ Unknown |

**Verification Steps**:
1. Go to: Resend Dashboard → Usage
2. Record emails sent
3. Types: verifications, password resets, alerts, privacy notices
4. Alert deduplication (30-min cooldown) prevents storms

**Warning Threshold**: 2,400 emails/month (80%)

---

## 3. Aggregated Summary

| Service | Within Free Tier? | % of Limit Used | Action Required |
|---|---|---|---|
| GitHub Actions | ⬜ Yes / ⬜ No / ⬜ Unknown | [ ]% | [ ] |
| Render | ⬜ Yes / ⬜ No / ⬜ Unknown | [ ]% | [ ] |
| Netlify | ⬜ Yes / ⬜ No / ⬜ Unknown | [ ]% | [ ] |
| Supabase | ⬜ Yes / ⬜ No / ⬜ Unknown | [ ]% | [ ] |
| Upstash Redis | ⬜ Yes / ⬜ No / ⬜ Unknown | [ ]% | [ ] |
| Cloudflare R2 | ⬜ Yes / ⬜ No / ⬜ Unknown | [ ]% | [ ] |
| Resend | ⬜ Yes / ⬜ No / ⬜ Unknown | [ ]% | [ ] |

**Overall ₹0/Month Target**: ⬜ MET / ⬜ NOT MET / ⬜ CANNOT VERIFY

---

## 4. Cost Verification Methodology

### Measurement Approach (When Access Available)

1. **Start of Month**: Record baseline usage for each service
2. **End of Month**: Record final usage
3. **Calculate**: (End - Start) = Monthly usage
4. **Compare**: Monthly usage vs Free tier limit
5. **Document**: Any overage charges in provider billing

### Data Sources Priority

| Priority | Source | Reliability |
|---|---|---|
| 1 | Provider billing dashboard (actual charges) | HIGH — Ground truth |
| 2 | Provider usage metrics dashboard | HIGH — Real-time |
| 3 | GitHub Actions workflow run logs | MEDIUM — Calculated |
| 4 | Application logs / metrics | LOW — Estimated |

### What NOT to Use
- ❌ Estimates from documentation
- ❌ Calculated projections without measurement
- ❌ "Should be" assumptions
- ❌ Previous month projections without verification

---

## 5. Escalation Triggers

| Trigger | Immediate Action | Investigation |
|---|---|---|
| Any service > 80% of free tier | Alert via monitoring | Check for usage spike |
| Any service > 95% of free tier | Emergency: pause non-critical workflows | Root cause analysis |
| Unexpected overage charge | Document, alert team | Check for misconfiguration |
| Free tier policy change detected | Assess impact, plan migration | Timeline: 30 days |

---

## 6. Quarterly Review Checklist

- [ ] Review free tier policy changes for all 7 services
- [ ] Test disaster recovery (validates backup integrity)
- [ ] Rotate credentials (security + validates access)
- [ ] Update this document with actual measurements
- [ ] Archive completed monthly reports
- [ ] Update cost projections based on actual usage trends

---

## 7. Document Control

| Version | Date | Author | Changes |
|---|---|---|---|
| 1.0 | 2026-12-14 | [Author] | Initial template |

**Location**: `COST_VERIFICATION_CHECKLIST.md` in repository root
**Retention**: Keep 12 months of monthly reports
**Related**: `docs/COST_AND_FREE_TIER_OPERATIONS.md` (architecture estimates)

---

## 8. Accountability Statement

> **This template cannot verify actual ₹0/month costs without administrative access to each provider's billing dashboard.**
> 
> When admin access is granted, complete the monthly report above and file as `COST_VERIFICATION_YYYY-MM.md`.
> 
> Until then, all cost claims remain **ESTIMATED** based on architecture analysis, not provider-confirmed billing data.