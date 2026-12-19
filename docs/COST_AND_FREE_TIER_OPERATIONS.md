# SmartSpend AI Cost and Free Tier Operations

## Executive Summary

**Target**: ₹0/month operational cost
**Architecture**: All services on free tiers with generous limits
**Risk**: Low - no single point of paid dependency

## Current Architecture Cost Breakdown

| Service | Tier | Monthly Cost | Free Tier Limits | Projected Usage | Headroom |
|---------|------|--------------|------------------|-----------------|----------|
| GitHub Actions | Free | ₹0 | 2,000 Linux min | ~1,400 min | 30% |
| Render Web | Free | ₹0 | 750 hrs, spins down | 730 hrs | 3% |
| Netlify | Free | ₹0 | 100 GB bandwidth | ~5 GB | 95% |
| Supabase | Free | ₹0 | 500 MB DB, 1 GB files | ~50 MB DB | 90% |
| Upstash Redis | Free | ₹0 | 10k cmds/day, 256 MB | ~5k cmds/day | 50% |
| Cloudflare R2 | Free | ₹0 | 10 GB, 1M Class A, 10M Class B | ~1 GB, 50k ops | 90%+ |
| Resend | Free | ₹0 | 3,000 emails | ~500 | 83% |

**Total Estimated**: ₹0/month ✅

## Detailed Service Analysis

### GitHub Actions
- **Workflows**: 4 scheduled + CI
- **CI**: ~15 min per run × 20 runs/month = 300 min
- **Backup**: Weekly × 4 × 6 min = 24 min
- **Monitoring**: Hourly × 24 × 30 × 1 min = 720 min
- **Outbox**: Every 2 hrs × 12 × 30 × 2 min = 720 min
- **Total**: ~1,764 min/month
- **Limit**: 2,000 min/month (private repo)
- **Headroom**: 236 min (12%)
- **Risk**: Low - can optimize monitoring frequency if needed

### Render Web Service
- **Behavior**: Spins down after 15 min inactivity
- **Cold Start**: 10-30 seconds
- **Hours**: 730 hrs/month (24/7)
- **Limit**: 750 hrs/month
- **Headroom**: 20 hrs (3%)
- **Mitigation**: Monitoring workflow pings hourly (keeps warm)

### Netlify
- **Static Hosting**: React/Vite build output
- **Bandwidth**: 100 GB/month
- **Build Minutes**: 300/month (included)
- **Functions**: Not used
- **Projected**: <5 GB bandwidth, <50 builds/month
- **Headroom**: >95%

### Supabase PostgreSQL
- **Database**: 500 MB
- **File Storage**: 1 GB (not used)
- **Bandwidth**: Not metered separately
- **Projected**: ~50 MB (19 tables, minimal data)
- **Headroom**: 90%
- **Inactivity Risk**: See below

### Upstash Redis
- **Commands**: 10,000/day
- **Storage**: 256 MB
- **Projected**: ~5,000 commands/day (rate limiting + alerting)
- **Headroom**: 50%
- **Eviction**: `allkeys-lru` (safe for rate limiting)

### Cloudflare R2
- **Storage**: 10 GB
- **Class A (write/list)**: 1M/month
- **Class B (read/head)**: 10M/month
- **Egress**: Free
- **Projected**: ~13 backups × 100 MB = 1.3 GB
- **Ops**: ~100 Class A, ~500 Class B/month
- **Headroom**: >99%

### Resend Email
- **Emails**: 3,000/month
- **Projected**: ~500/month (verifications, password resets, alerts)
- **Headroom**: 83%
- **Idempotency**: Keys prevent duplicate sends

## Verified Actual Costs

> **Status**: BLOCKED - Cannot access actual billing data without organization admin permissions

### What Would Need Verification
| Service | How to Verify | Access Required |
|---------|---------------|-----------------|
| GitHub Actions | Settings → Billing → Actions minutes | Org admin |
| Render | Dashboard → Billing | Account owner |
| Netlify | Team settings → Billing | Team owner |
| Supabase | Project → Settings → Billing | Project owner |
| Upstash | Console → Usage | Account owner |
| Cloudflare R2 | Dashboard → R2 → Usage | Account owner |
| Resend | Dashboard → Usage | Account owner |

### Measurement Methodology
When access is available:
1. Record current month usage at start/end
2. Calculate daily average × 30
3. Compare to free tier limits
4. Document any overage charges
5. Set up billing alerts at 80% threshold

## Free Tier Assumptions (Explicit)

| Assumption | Risk if Wrong | Mitigation |
|------------|---------------|------------|
| GitHub Actions 2,000 min applies to private repos | Could be 0 for private | Verify in Settings → Billing |
| Render 750 hrs includes cold time | Only active hours counted | Monitor keeps service warm |
| Supabase 500 MB includes indexes | Only table data counted | Monitor via dashboard |
| Upstash 10k commands = all ops | Only GET/SET counted | Includes INCR, EXPIRE |
| R2 10 GB = total storage | Compressed size counted | Backups already compressed |
| Resend 3k = all transactional | Marketing separate | Only transactional used |

## Usage Thresholds (Alert at 80%)

| Metric | Threshold | Action |
|--------|-----------|--------|
| GitHub Actions minutes | 1,600/month | Reduce monitoring frequency |
| Render hours | 600/month | Investigate spin-down |
| Supabase DB size | 400 MB | Archive old data |
| Redis commands | 8,000/day | Optimize rate limiting |
| R2 storage | 8 GB | Run retention cleanup |
| Resend emails | 2,400/month | Batch notifications |

## Overage Risks

### High Risk
1. **GitHub Actions**: If CI runs increase (more PRs, flaky tests)
   - Mitigation: Cache dependencies, parallel jobs, self-hosted runners

2. **Render**: If service doesn't spin down (constant traffic)
   - Mitigation: Monitoring keeps it warm intentionally

### Medium Risk
3. **Supabase**: Inactivity pause (see below)
   - Mitigation: Monitoring pings hourly

4. **R2**: If backup size grows unexpectedly
   - Mitigation: Retention policy, compression

### Low Risk
5. **Netlify**: Bandwidth spike (viral content)
   - Mitigation: Static assets cached, CDN

6. **Resend**: Alert storm (many failures at once)
   - Mitigation: Alert deduplication (30-min cooldown)

## Supabase Inactivity Risk

### Current Policy (As of 2024)
- **Free Tier**: Projects paused after 7 days of inactivity
- **Inactivity Definition**: No database connections
- **Recovery**: Auto-resume on connection (10-30 sec delay)
- **Data**: Preserved during pause

### SmartSpend AI Protection
- **Monitoring Workflow**: Runs hourly → creates DB connection
- **Backup Workflow**: Weekly → creates DB connection
- **Outbox Processor**: Every 2 hours → creates DB connection
- **Result**: Maximum 2 hours between connections (well within 7 days)

### Verified Behavior
> **Status**: UNVERIFIED - Cannot test pause/resume without waiting 7+ days

### Safest No-Cost Operating Procedure
1. Keep monitoring workflow enabled (hourly ping)
2. Do NOT add artificial "keepalive" - adds complexity
3. Document: "If Supabase pauses, first request after pause experiences 10-30s delay"
4. Monitor: GitHub Actions workflow runs (visible in Actions tab)

### What NOT to Do
- ❌ Add cron job to ping DB every 6 days (redundant, masks real issue)
- ❌ Upgrade to paid Supabase plan (violates ₹0 target)
- ❌ Disable monitoring to "save minutes" (loses inactivity protection)

## Render Architecture Verification

### Current Setup
- **Service Type**: Web Service (not PostgreSQL)
- **Database**: Supabase (external, persistent)
- **Render PostgreSQL**: NOT USED (would be ephemeral on free tier)
- **Persistence**: Only build artifacts (ephemeral)

### Verification
```
✅ Production data in Supabase (persistent)
✅ Render only hosts FastAPI application
✅ No data stored in Render filesystem
✅ Environment variables in Render dashboard (not repo)
✅ Cold starts acceptable for personal finance app
```

### Free Tier Limitations
| Limitation | Impact | Mitigation |
|------------|--------|------------|
| Spins down after 15 min idle | Cold start on first request | Monitoring pings hourly |
| No custom domain on free | Use render.com subdomain | Acceptable for staging |
| Shared CPU | Variable performance | Personal use, not high-throughput |
| 512 MB RAM | Sufficient for FastAPI | Monitor memory usage |

## Cost Uncertainties (Documented)

| Uncertainty | Impact | Status |
|-------------|--------|--------|
| Actual GitHub Actions billing | Could be charged if private repo policy changes | BLOCKED - need org admin |
| Supabase inactivity policy change | Could reduce to 1 day | UNVERIFIED - monitor changelog |
| Render free tier discontinuation | Service would need migration | LOW - Render commits to free tier |
| R2 pricing change | Cloudflare could charge | LOW - R2 free tier is strategic |
| Resend free tier reduction | Could reduce to 1k emails | MEDIUM - monitor |

## Steps to Avoid Unintended Charges

### Immediate (Do Now)
1. ✅ Set GitHub Actions concurrency limits (already done)
2. ✅ Set workflow timeouts (already done)
3. ✅ Disable workflow_dispatch on expensive workflows (done)
4. ✅ Use `cancel-in-progress: false` to avoid queue buildup

### Monthly Review
1. Check GitHub Actions minutes used (Settings → Billing)
2. Check Render hours (Dashboard → Usage)
3. Check Supabase DB size (Dashboard → Database)
4. Check Redis commands (Upstash Console)
5. Check R2 storage/ops (Cloudflare Dashboard)
6. Check Resend emails (Dashboard)

### Quarterly Review
1. Review free tier policy changes for all services
2. Test disaster recovery (validates backup integrity)
3. Rotate credentials (security + validates access)
4. Update this document with actual measurements

### Emergency Procedures
| Trigger | Action |
|---------|--------|
| GitHub Actions > 1,800 min | Pause monitoring workflow, investigate CI |
| Render > 700 hrs | Check for runaway process, add spin-down |
| Supabase > 400 MB | Run data archival, check for leaks |
| R2 > 8 GB | Run retention cleanup manually |
| Resend > 2,500 emails | Check for alert storm, fix root cause |

## Cost Verification Checklist

**See `COST_VERIFICATION_CHECKLIST.md` in repository root for the complete verification template.**

When billing access is available:
- [ ] GitHub Actions: Record min used, min included, overage
- [ ] Render: Record hours used, hours included, overage
- [ ] Netlify: Record bandwidth, build minutes, overage
- [ ] Supabase: Record DB size, file storage, overage
- [ ] Upstash: Record commands, storage, overage
- [ ] Cloudflare R2: Record storage, Class A/B ops, overage
- [ ] Resend: Record emails sent, overage

**Document actual costs in `COST_VERIFICATION_YYYY-MM.md`**

---

*Last Updated: 2024-12-14*
*Review Monthly*
*Status: ESTIMATED - Actual billing BLOCKED pending admin access*