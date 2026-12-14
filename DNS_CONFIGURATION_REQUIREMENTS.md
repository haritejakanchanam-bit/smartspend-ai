# SMARTSPEND AI — DNS CONFIGURATION REQUIREMENTS

## Overview

This document specifies the DNS records required for SmartSpend AI staging and production deployment. 
Domain ownership must be verified before any DNS changes are requested.

---

## Domain Ownership

**Required before DNS changes:**
- Verify ownership of `smartspend.ai` domain (or your designated domain)
- Confirm registrar and DNS provider
- Ensure administrative access is available

**Typical providers:**
- GoDaddy
- Namecheap
- AWS Route 53
- Cloudflare
- Google Domains

---

## Staging DNS Records

### Required Records for `api-staging.smartspend.ai` and `app-staging.smartspend.ai`

| Record Type | Hostname | Value | TTL | Notes |
|-------------|----------|-------|-----|-------|
| A | `api-staging.smartspend.ai` | Render web service IP | 300 sec | Points to Render deployed service |
| A | `app-staging.smartspend.ai` | Netlify deployment IP | 300 sec | Points to Netlify deployed site |
| CNAME | `api-staging.smartspend.ai` | `smartspend-api-staging.onrender.com` | 300 sec | Alternative: direct CNAME to Render |
| CNAME | `app-staging.smartspend.ai` | `app-staging.smartspend.ai.netlify.app` | 300 sec | Alternative: direct CNAME to Netlify |

### DNS Provider Configuration Steps

#### 1. Add A Records (or CNAMEs)

**Option A: CNAME Records (Recommended)**

```
api-staging.smartspend.ai  CNAME  smartspend-api-staging.onrender.com
app-staging.smartspend.ai  CNAME  app-staging.smartspend.ai.netlify.app
```

**Option B: A Records**

```
api-staging.smartspend.ai  A  165.22.XX.XX  (Render allocated IP)
app-staging.smartspend.ai  A  23.255.XX.XX  (Netlify allocated IP)
```

*Note: A records require IP updates when services restart; CNAMEs are more stable.*

#### 2. Add TXT Records for Verification (if required by provider)

```
_verified.smartspend.ai  TXT  "smartspend-deployment-staging"
```

#### 3. Configure HTTPS

- Both Render and Netlify provide free HTTPS certificates automatically
- DNS-01 challenge may be required if using custom domains
- Let Encrypt auto-validation via CNAME verification

---

## Production DNS Records

### Required Records for `api.smartspend.ai`, `app.smartspend.ai`, `smartspend.ai`, `www.smartspend.ai`

| Record Type | Hostname | Value | TTL | Notes |
|-------------|----------|-------|-----|-------|
| A | `api.smartspend.ai` | Render web service IP | 300 sec | Points to Render deployed service |
| A | `app.smartspend.ai` | Netlify deployment IP | 300 sec | Points to Netlify deployed site |
| CNAME | `api.smartspend.ai` | `smartspend-api.onrender.com` | 300 sec | Direct CNAME to Render |
| CNAME | `app.smartspend.ai` | `app.smartspend.ai.netlify.app` | 300 sec | Direct CNAME to Netlify |

### Additional Production Records

| Record Type | Hostname | Value | TTL | Notes |
|-------------|----------|-------|-----|-------|
| TXT | `smartspend.ai` | `v=spf1 include:_spf.google.com ~all` | 3600 | SPF record for email auth (if using Gmail) |
| TXT | `_domainkey.smartspend.ai` | DKIM record | 3600 | If using Google Workspace email |
| MX | `smartspend.ai` | `mail.smartspend.ai` | 3600 | If using custom mail server |
| CAA | `smartspend.ai` | `0 issue "letsencrypt.org"` | 3600 | Certificate authority authorization |

---

## CORS and Frontend Origin Configuration

### Staging: `app-staging.smartspend.ai`

```
FRONTEND_ORIGINS = "https://app-staging.smartspend.ai"
```

- Must use HTTPS scheme
- No wildcard (`*`) allowed
- No trailing slash
- No default ports (443/80) - omit them
- Lowercase hostname required

### Production: `app.smartspend.ai`

```
FRONTEND_ORIGINS = "https://app.smartspend.ai"
```

- Same constraints as staging
- Must exactly match the deployed Netlify URL
- If using custom domain `app.smartspend.ai`, the origin must be `https://app.smartspend.ai`

---

## Render Dashboard Configuration

### Required Environment Variables

When configuring the Render dashboard (after DNS propagation):

1. **DATABASE_URL** — Secret
   - Format: `postgresql+psycopg2://user:pass@hostname:5432/dbname?sslmode=require`
   - Provided by Render PostgreSQL service
   - `sync: false` (kept in secret store, not in code)

2. **FRONTEND_ORIGINS** — Secret
   - Format: `"https://app.smartspend.ai"` (production)
   - Format: `"https://app-staging.smartspend.ai"` (staging)
   - One exact origin, no wildcard
   - `sync: false`

3. **REDIS_URL** — Secret
   - Production: `rediss://hostname:6379/0` (Upstash TLS)
   - Staging: `redis://hostname:6379/0` (plain, free tier limitation)
   - `sync: false`

4. **JWT_SECRET_KEY** — Static secret (not auto-generated)
   - Generate once: `python -c "import secrets; print(secrets.token_urlsafe(48))"`
   - Store as plain secret in Render (not `generateValue: true`)
   - Must persist across deploys to avoid invalidating all sessions

5. **DATABASE_POOL_SETTINGS** — Recommended for Supabase free tier
   - `DB_POOL_SIZE=2` (SQLAlchemy pool size)
   - `DB_MAX_OVERFLOW=3` (max overflow connections)
   - `DB_POOL_TIMEOUT=10` (seconds to wait for connection)
   - `DB_POOL_RECYCLE=1800` (recycle every 30 min, below Supabase idle timeout)

6. **PRIVACY_CONTACT_EMAIL** — Secret
   - e.g., `privacy@smartspend.ai`
   - Used in privacy API responses and audit logging

6. **EMAIL_PROVIDER** — Secret (if configured)
   - e.g., `resend` or `smtp`

7. **EMAIL_SENDER** — Secret
   - e.g., `SmartSpend AI <no-reply@smartspend.ai>`

8. **SMTP_PASSWORD** — Secret (if using SMTP)
   - App-specific password from email provider

---

## Netlify Dashboard Configuration

### Required Build Environment Variables

When configuring Netlify dashboard (after DNS propagation):

1. **VITE_API_BASE_URL** — Build-time variable
   - Staging: `https://api-staging.smartspend.ai`
   - Production: `https://api.smartspend.ai`
   - Used by frontend to connect to backend

2. **NODE_VERSION** — Build environment
   - Set to `22` (matching render.staging.yaml and ci.yml)

3. **NPM_FLAGS** — Optional
   - `--legacy-peer-deps` if build warnings occur

---

## DNS Propagation and Verification

### Expected Propagation Times

| Record Type | Typical Propagation | Maximum |
|-------------|---------------------|---------|
| A Records | 1-5 minutes | 24 hours |
| CNAME Records | 1-5 minutes | 24 hours |
| TXT Records | 1-5 minutes | 24 hours |

### Verification Commands (when internet access available)

```bash
# Check A record resolution
dig api-staging.smartspend.ai
dig app-staging.smartspend.ai

# Check CNAME resolution
dig +short api-staging.smartspend.ai

# Check HTTPS certificate
openssl s_client -connect api-staging.smartspend.ai:443 -servername api-staging.smartspend.ai

# Check HTTP responses
curl -I https://api-staging.smartspend.ai/health/ready
curl -I https://app-staging.smartspend.ai
```

---

## Critical Infrastructure Rules

### 1. Never Use localhost in DATABASE_URL for Render

- Render provides DATABASE_URL as a secret connecting to their PostgreSQL service
- Using `localhost` or `127.0.0.1` will cause the service to fail
- Always use the secret provided by Render PostgreSQL

### 2. Staging Database Must Be Separate from Production

- `render.yaml`: production DATABASE_URL
- `render.staging.yaml`: staging DATABASE_URL (different database)
- Do not copy real local financial records to staging
- Use synthetic test data only

### 3. Free Tier Limitations

- Web services sleep after 15 min of inactivity
- Free PostgreSQL scales to zero after 5 min; no automatic backups
- Free Valkey/Redis: non-persistent, caching only
- Cold starts are expected; migration runner handles bootstrap
- Not suitable for 24/7 production financial application without paid plan

### 4. DNS Propagation Wait

- Always wait full 24 hours after DNS changes before deploying
- Test with `dig` and `curl` before considering changes failed
- Do not retry endlessly; document errors and request network team assistance

### 5. Environment Separation

- Production: `APP_ENV=production`, `AUTH_COOKIE_SAMESITE=none`
- Staging: `APP_ENV=staging`, `AUTH_COOKIE_SAMESITE=lax`
- Never mix production and staging secrets
- FRONTEND_ORIGINS must match the exact deployment environment

---

## Owner Action Required

| Action | Reason | Service/Dashboard | Cost |
|--------|--------|-------------------|------|
| Verify domain ownership | Required before DNS changes | Domain registrar | None |
| Add DNS records (A/CNAME) | Route staging/production URLs | DNS provider (GoDaddy/Route53/Cloudflare) | None |
| Configure Render secrets | DATABASE_URL, FRONTEND_ORIGINS, etc. | Render dashboard | Free tier (limited) |
| Configure Netlify build vars | VITE_API_BASE_URL | Netlify dashboard | Free tier |
| Choose email provider | Required for registration/password reset | Resend/SendGrid/SMTP provider | Free tier / Paid |
| Approve staging deployment | Required before E2E tests | Owner approval | None |
| Approve production deployment | Required before go-live | Owner approval | None |

---

*This document was prepared for the autonomous engineering mission. 
DNS changes should only be made after owner approval and with full understanding of 
the proxy/network restrictions in the current environment.*