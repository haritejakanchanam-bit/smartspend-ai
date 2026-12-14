# SafeLine WAF Setup for SmartSpend AI

This document describes how to deploy and configure **SafeLine WAF** (github.com/chaitin/SafeLine) for a SmartSpend AI staging server running on Linux.

> **Note**: This is documentation only. No installation or deployment is performed.

---

## Overview

SafeLine is an open-source Web Application Firewall (WAF) based on Nginx + Lua, designed to protect web applications from common attacks (SQLi, XSS, RCE, etc.) with minimal configuration.

**Repository**: https://github.com/chaitin/SafeLine

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        Staging Server                            │
├─────────────────────────────────────────────────────────────────┤
│  Internet → SafeLine WAF (port 80/443) → SmartSpend App         │
│                          │                                       │
│                    ┌──────┴──────┐                                │
│                    │  Frontend   │                                │
│                    │  (Nginx/    │                                │
│                    │  Static)    │                                │
│                    └──────┬──────┘                                │
│                           │                                       │
│                    ┌──────┴──────┐                                │
│                    │   Backend   │                                │
│                    │ (FastAPI    │                                │
│                    │  :8000)     │                                │
│                    └─────────────┘                                │
└─────────────────────────────────────────────────────────────────┘
```

---

## Prerequisites

- **Linux server** (Ubuntu 22.04+, Debian 12+, CentOS 8+, or compatible)
- **Docker** and **Docker Compose** installed
- **Domain name** pointed to server IP (for HTTPS via Let's Encrypt)
- **SmartSpend AI** already deployed and running locally on the server
- Minimum **2 CPU cores, 4 GB RAM** for SafeLine + app

---

## Installation

### 1. Install Docker (if not already installed)

```bash
# Ubuntu/Debian
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
newgrp docker

# Install Docker Compose (standalone)
sudo curl -L "https://github.com/docker/compose/releases/latest/download/docker-compose-$(uname -s)-$(uname -m)" -o /usr/local/bin/docker-compose
sudo chmod +x /usr/local/bin/docker-compose
```

### 2. Deploy SafeLine via Docker Compose

Create `/opt/safeline/docker-compose.yml`:

```yaml
version: '3.8'

services:
  safeline:
    image: chaitin/safeline:latest
    container_name: safeline
    restart: unless-stopped
    ports:
      - "80:80"
      - "443:443"
    volumes:
      - safeline-data:/data
      - /etc/localtime:/etc/localtime:ro
    environment:
      - TZ=Asia/Kolkata
      # Optional: Enable dashboard on port 9443 (restrict via firewall!)
      # - SAFELINE_DASHBOARD_PORT=9443
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:80/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 40s

volumes:
  safeline-data:
```

Start SafeLine:
```bash
cd /opt/safeline
docker-compose up -d
```

### 3. Verify SafeLine is Running

```bash
docker-compose logs -f safeline
# Wait for: "SafeLine started successfully"

# Test health endpoint
curl http://localhost/health
```

---

## Configuration for SmartSpend AI

### 1. Access SafeLine Dashboard

By default, SafeLine dashboard is available at `https://your-domain:9443` (if enabled).
**Important**: Restrict dashboard access via firewall (SSH tunnel or IP whitelist only).

```bash
# SSH tunnel for secure dashboard access
ssh -L 9443:localhost:9443 user@staging-server
# Then open https://localhost:9443 in browser
```

### 2. Add Upstream Services

In SafeLine Dashboard → **Sites** → **Add Site**:

**Frontend (Static Files):**
- Site name: `smartspend-frontend`
- Domain: `app-staging.yourdomain.com`
- Upstream: `http://host.docker.internal:5173` (or your frontend server IP)
- Enable: HTTPS (Let's Encrypt), HSTS, CSP

**Backend API:**
- Site name: `smartspend-backend`
- Domain: `api-staging.yourdomain.com`
- Upstream: `http://host.docker.internal:8000`
- Enable: HTTPS, Rate limiting, WAF rules

> **Note**: Inside Docker container, `host.docker.internal` resolves to the host machine. On Linux, you may need `--add-host=host.docker.internal:host-gateway` in docker-compose.

### 3. Configure WAF Rules

In SafeLine Dashboard → **WAF Configuration**:

**Recommended rule sets for SmartSpend AI:**
- ✅ SQL Injection protection
- ✅ XSS protection
- ✅ Path traversal protection
- ✅ Command injection protection
- ✅ File upload protection
- ✅ Rate limiting (per IP: 100 req/min for API, 10 req/min for auth endpoints)
- ✅ Bot/Crawler detection
- ✅ HTTP protocol compliance

**Custom rules for SmartSpend endpoints:**
```nginx
# Protect auth endpoints with stricter rate limiting
location /auth/login {
    limit_req zone=auth_limit burst=5 nodelay;
    proxy_pass http://backend;
}

location /auth/register {
    limit_req zone=auth_limit burst=3 nodelay;
    proxy_pass http://backend;
}

# Protect receipt upload endpoint
location /api/tax/receipt-scan {
    limit_req zone=upload_limit burst=2 nodelay;
    client_max_body_size 5M;
    proxy_pass http://backend;
}
```

### 4. SSL/TLS Configuration

SafeLine automatically provisions Let's Encrypt certificates:
1. Ensure domain DNS points to server IP
2. In dashboard: Site → SSL → Enable "Auto SSL"
3. Certificates auto-renew every 60 days

---

## Integration with SmartSpend AI

### 1. Update Frontend Build for Staging

In `frontend/.env.staging`:
```env
VITE_API_BASE_URL=https://api-staging.yourdomain.com
```

Build and deploy:
```bash
cd frontend
npm run build -- --mode staging
```
Deploy `dist/` to nginx or static hosting behind SafeLine.

### 2. Backend CORS for SafeLine

In `backend/.env.staging`:
```env
FRONTEND_ORIGINS=https://app-staging.yourdomain.com
APP_ENV=staging
```

### 3. Health Checks Through SafeLine

Add SafeLine health check to your monitoring:
```bash
# Frontend health
curl -f https://app-staging.yourdomain.com/health

# Backend health
curl -f https://api-staging.yourdomain.com/health
```

---

## Monitoring & Alerting

### 1. SafeLine Logs

```bash
# View real-time WAF logs
docker-compose logs -f safeline

# Export logs to file for analysis
docker-compose logs safeline > safeline-$(date +%Y%m%d).log
```

### 2. Key Metrics to Monitor

| Metric | Alert Threshold |
|--------|-----------------|
| Blocked requests/minute | > 100/min sustained |
| High-risk attacks detected | > 0 (investigate immediately) |
| SafeLine CPU usage | > 80% for 5 min |
| SafeLine memory usage | > 80% |
| Upstream response time | > 2s p95 |
| SSL certificate expiry | < 30 days |

### 3. Integration with Prometheus/Grafana

SafeLine exposes metrics at `/metrics` (if enabled). Add to `prometheus.yml`:

```yaml
scrape_configs:
  - job_name: 'safeline'
    static_configs:
      - targets: ['staging-server:9443']
```

---

## Troubleshooting

### SafeLine won't start
```bash
docker-compose logs safeline
# Common issues: port 80/443 already in use, volume permissions
```

### Upstream connection refused
```bash
# Check if SmartSpend services are running on host
curl http://localhost:5173/health
curl http://localhost:8000/health

# Check Docker network
docker network inspect bridge
```

### False positives blocking legitimate traffic
1. Check SafeLine Dashboard → **Attack Logs**
2. Identify the rule causing false positive
3. Add exception: **WAF Rules** → **Custom Rules** → **Whitelist**
4. Test and monitor

### Performance issues
- Increase Docker resources: `docker update --cpus=4 --memory=4g safeline`
- Enable caching for static assets
- Tune Nginx worker processes in SafeLine config

---

## Backup & Recovery

```bash
# Backup SafeLine data (config, certs, logs)
tar -czf safeline-backup-$(date +%Y%m%d).tar.gz /opt/safeline/data

# Restore
tar -xzf safeline-backup-YYYYMMDD.tar.gz -C /
docker-compose restart safeline
```

---

## Upgrading SafeLine

```bash
cd /opt/safeline
docker-compose pull
docker-compose up -d
```
SafeLine handles migrations automatically.

---

## Security Considerations

1. **Dashboard access**: Never expose port 9443 publicly. Use SSH tunnel or VPN.
2. **API keys**: SafeLine dashboard uses token auth. Rotate tokens periodically.
3. **Log retention**: Configure log rotation to prevent disk exhaustion.
4. **Fail2ban**: Add fail2ban for SSH and SafeLine dashboard.
5. **Network segmentation**: Place SafeLine in DMZ, app servers in private subnet.

---

## Resources

- **Official Documentation**: https://docs.safeline.community/
- **GitHub Repository**: https://github.com/chaitin/SafeLine
- **Community Support**: https://github.com/chaitin/SafeLine/discussions
- **SmartSpend AI Security Reports**: See `SMARTSPEND_AI_18_LOCK_SECURITY_AUDIT_REPORT.md`

---

*Document version: 1.0*  
*Last updated: 2026-12-10*  
*For SmartSpend AI staging environment (Linux only)*
