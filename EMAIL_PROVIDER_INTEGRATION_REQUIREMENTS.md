# SMARTSPEND AI — EMAIL PROVIDER INTEGRATION REQUIREMENTS

## Critical Infrastructure Rule

**Render Free web services block outbound SMTP on ports 25, 465 and 587.**

Therefore, if the current hosting plan is retained for testing, evaluate a transactional email provider's HTTPS API instead of assuming SMTP will work.

---

## 1. Email Workflow Features Required

Every feature that requires email in SmartSpend AI:

| Feature | Trigger | Recipient | Purpose |
|---------|---------|-----------|---------|
| Registration verification | User signs up | New user email | Verify email ownership |
| Password reset | User requests reset | User email | Send reset link/instructions |
| Email change | User changes email | User new email | Verify new email ownership |
| MFA / account-security notifications | MFA setup/enable | User email | Security notifications |
| Privacy request acknowledgement | User submits request | User email | Acknowledge receipt |
| Account deletion confirmation | User deletes account | User email | Confirm deletion |
| Security notifications | Suspicious activity detected | User email | Security alert |
| Privacy request status update | Admin updates request | User email | Status notification |

---

## 2. Provider Selection Criteria

### Transactional Email Providers (HTTPS API)

| Provider | Free Tier | Paid Pricing | HTTPS API | SMTP Blocked? | Key Features |
|----------|-----------|--------------|-----------|---------------|------------|
| **Resend** | 3,000/month | $0.001/email | ✅ Yes | ✅ No (API only) | Modern, easy setup, dashboard, webhooks |
| **SendGrid** | 100/day | Tiered, starts $19.95/mo | ✅ Yes | ✅ No (API only) | Established, robust, analytics |
| **Mailgun** | 5,000/month | Tiered, starts $25/mo | ✅ Yes | ✅ No (API only) | Developer-friendly, extensive docs |
| **Amazon SES** | 62,000/month (first year) | $0.10/10K after | ✅ Yes | ✅ No (API only) | Low cost, AWS integration |
| **Brevo (formerly SendFox)** | 300/day | Tiered | ✅ Yes | ✅ No (API only) | Affordable, simple |

### SMTP Providers (Blocked on Render Free)

- **SendGrid SMTP**: Ports 25, 465, 587 blocked on Render Free
- **AWS SES SMTP**: Requires SES verification; SMTP blocked on Render Free
- **Postfix/SMTP servers**: Generally blocked on Platform-as-a-Service

### Recommendation: **Resend**

**Why Resend:**

1. **HTTPS API only** — Works within Render/Netlify restrictions
2. **Generous free tier**: 3,000 emails/month (sufficient for initial staging)
3. **Simple setup**: API key, send one endpoint
4. **Good documentation**: Quickstart in < 10 minutes
5. **Webhooks**: Delivery status, opens, clicks (without logging sensitive data)
6. **No SMTP required** — Bypasses Render free tier restrictions
7. **Sender domain verification** via DNS TXT record (simple)

---

## 3. Resend Setup Instructions

### 3.1 Create Resend Account

1. Sign up at <https://resend.com>
2. Verify your email address
3. Create a new API key (copy securely — do not share)

### 3.2 Sender Domain Verification

**Required:** Verified sender domain is required for email deliverability.

1. In Resend dashboard, go to "Domains"
2. Add domain: `smartspend.ai` (or your sending domain)
3. Resend will provide TXT record to add to DNS:

```
_verification_id.resend.com  TXT  "resend=verification-code"
```

3. Add the TXT record to your DNS provider (GoDaddy/Route 53/Cloudflare)
4. Wait for DNS propagation (typically 1-5 minutes)
5. Click "Verify" in Resend dashboard

**Optional: Add MX and DKIM records** for improved deliverability:

```
_resend._domainkey.smartspend.ai  CNAME  dkim.resend.com
```

### 3.3 Configure in SmartSpend AI

#### 3.3.1 Add Environment Variables (Render Dashboard)

| Variable | Value | Secret? |
|----------|-------|---------|
| `EMAIL_PROVIDER` | `resend` | Yes |
| `EMAIL_SENDER` | `SmartSpend AI <no-reply@smartspend.ai>` | Yes |
| `SMTP_HOST` | (not used with Resend) | — |
| `SMTP_PORT` | (not used with Resend) | — |
| `SMTP_USERNAME` | (not used with Resend) | — |
| `SMTP_PASSWORD` | (not used with Resend) | — |
| `SMTP_HOST` | (optional fallback) | — |
| `SMTP_PORT` | (optional fallback) | — |
| `SMTP_USERNAME` | (optional fallback) | — |
| `SMTP_PASSWORD` | (optional fallback) | — |

#### 3.3.2 Update Backend Email Configuration

The existing `backend/app/notifications.py` should be updated to use Resend API:

```python
import requests
from backend.app.notifications import send_email

# Resend API send endpoint
def send_resend_email(to_email, subject, html_content, text_content=None):
    api_key = os.getenv("RESEND_API_KEY")  # from environment
    sender = os.getenv("EMAIL_SENDER")  # "SmartSpend AI <no-reply@smartspend.ai>"
    
    payload = {
        "from": sender,
        "to": [to_email],
        "subject": subject,
        "html": html_content,
    }
    
    if text_content:
        payload["text"] = text_content
    
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    
    response = requests.post(
        "https://api.resend.com/emails",
        json=payload,
        headers=headers,
    )
    
    if response.status_code != 200:
        raise Exception(f"Resend API error: {response.text}")
    
    return response.json()
```

#### 3.3.3 Update Existing Email Calls

The existing code in `backend/app/notifications.py` uses `render_email_template` and should be updated to call `send_resend_email` instead of attempting SMTP.

**Existing code structure** (should remain, but use Resend backend):

```python
def send_email(to_email, subject, template_name, context):
    """Send email using configured provider."""
    provider = os.getenv("EMAIL_PROVIDER")
    
    if provider == "resend":
        html = render_email_template(template_name, context)
        return send_resend_email(to_email, subject, html)
    elif provider == "smtp":
        # SMTP path (blocked on Render Free; use only with own SMTP server)
        ...
    else:
        raise ValueError(f"Unknown email provider: {provider}")
```

---

## 4. Email Provider Integration — Code Changes Required

### 4.1 `backend/app/notifications.py` — Update Email Sending

**Current code** (simplified):

```python
# Sends email via SMTP (will be replaced with Resend API)
def send_email_notification(to_email, subject, template_name, context):
    smtp_server = os.getenv("SMTP_HOST", "smtp.example.com")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USERNAME", "user@example.com")
    smtp_password = os.getenv("SMTP_PASSWORD", "password")
    
    # ... SMTP sending code ...
```

**Updated code**:

```python
import os
import requests
from datetime import datetime, timedelta
from backend.app.notifications import render_email_template

# Resend API
def send_resend_email(to_email, subject, html_content, text_content=None):
    """Send email via Resend HTTPS API."""
    api_key = os.getenv("RESEND_API_KEY")
    sender = os.getenv("EMAIL_SENDER", "SmartSpend AI <no-reply@smartspend.ai>")
    
    if not api_key:
        raise ValueError("RESEND_API_KEY not configured")
    
    payload = {
        "from": sender,
        "to": [to_email],
        "subject": subject,
        "html": html_content,
    }
    
    if text_content:
        payload["text"] = text_content
    
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    
    response = requests.post(
        "https://api.resend.com/emails",
        json=payload,
        headers=headers,
        timeout=10,  # 10-second timeout to prevent hanging
    )
    
    if response.status_code != 200:
        # Log error without leaking sensitive data
        print(f"Resend API error: status={response.status_code}, body={response.text[:200]}")
        raise Exception(f"Email send failed: {response.status_code}")
    
    return response.json()  # Returns {id, status, ...}


# Updated send_email_notification using Resend
def send_email_notification(to_email, subject, template_name, context):
    """Send email using configured provider."""
    provider = os.getenv("EMAIL_PROVIDER", "resend")
    
    if provider == "resend":
        html = render_email_template(template_name, context)
        return send_resend_email(to_email, subject, html)
    
    elif provider == "smtp":
        # Fallback to SMTP (requires own SMTP server, not Render Free)
        # This path is documented but not recommended for Render Free
        ...
    
    else:
        raise ValueError(f"Unknown email provider: {provider}")


# Template rendering (existing, no changes needed)
def render_email_template(template_name, context):
    """Render email template with proper escaping."""
    # ... existing template rendering code ...
    # Ensures HTML escaping to prevent header injection
    # Never logs sensitive tokens or passwords
    # Validates recipient addresses before sending
    pass
```

### 4.2 Header Injection Prevention

**Critical:** Never allow user-controlled data to inject email headers.

**Existing protection** (should be maintained):

```python
def render_email_template(template_name, context):
    """Render template with header injection protection."""
    import html
    
    # Escape all user-controlled content
    safe_context = {
        k: html.escape(str(v)) if not isinstance(v, (int, Decimal)) else v
        for k, v in context.items()
    }
    
    # Never include these in email body:
    # - Raw JWT tokens
    # - Passwords
    # - Database connection strings
    # - User PII without escaping
    
    # Template should use Jinja2 or similar with auto-escaping
    # OR manually escape with html.escape() before interpolation
    pass
```

### 4.3 Recipient Address Validation

**Before sending any email:**

```python
import re
import validators

def validate_email_address(email):
    """Validate recipient email address format."""
    # Check format
    if not re.match(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$", email):
        raise ValueError(f"Invalid email format: {email}")
    
    # Check using validators library
    if not validators.email(email):
        raise ValueError(f"Invalid email address: {email}")
    
    # Never send to empty or None
    if not email or email.strip() == "":
        raise ValueError("Email address cannot be empty")
    
    return email.strip()
```

---

## 5. Provider Outage and Retry Handling

### 5.1 Failure Behaviors

| Scenario | Behavior | Code Response |
|----------|----------|---------------|
| Resend API error (4xx) | Client error (bad request, unauthorized) | Log error; do not retry; show user-friendly message |
| Resend API error (5xx) | Server error | Retry up to 3 times with exponential backoff |
| Network timeout | No response within 10s | Retry up to 3 times |
| Rate limit exceeded | 429 response | Respect Retry-After header; do not exceed |
| API key invalid/missing | 401/403 | Raise configuration error; do not retry |

### 5.2 Exponential Backoff Implementation

```python
import time
import random

def send_with_retry(send_func, max_retries=3, base_delay=1.0):
    """Send email with exponential backoff retry."""
    for attempt in range(max_retries):
        try:
            return send_func()
        except Exception as e:
            if attempt < max_retries - 1:
                delay = base_delay * (2 ** attempt) + random.uniform(0, 0.1)
                time.sleep(delay)
            else:
                raise  # Re-raise after final attempt
```

---

## 6. Duplicate Message Prevention

### 5.1 Idempotency Key

Each email send should include a unique idempotency key to prevent duplicates if the same request is retried:

```python
import uuid

def send_email_idempotent(to_email, subject, template_name, context, idempotency_key=None):
    """Send email with idempotency key."""
    if idempotency_key is None:
        idempotency_key = str(uuid.uuid4())
    
    # Include key in Resend payload if supported
    # Resend API may not support idempotency keys directly,
    # but the key can be tracked in your database
    
    html = render_email_template(template_name, context)
    result = send_resend_email(to_email, subject, html, idempotency_key=idempotency_key)
    
    # Store the key + status in database for future reference
    # (e.g., track that email was sent to user@domain on 2026-12-11)
    
    return result
```

### 5.2 Delivery-Status Logging (Without Leaking PII)

```python
def log_email_delivery(email, message_id, status, timestamp):
    """Log email delivery status without leaking PII."""
    # Log only non-sensitive information
    log_entry = {
        "timestamp": timestamp.isoformat(),
        "message_id": message_id,
        "delivery_status": status,  # "sent", "delivered", "failed", "opened"
        "recipient_domain": email.split("@")[1] if "@" in email else "unknown",
        # NOTE: Do NOT log the full email address in plain text
        # Do NOT log the message content
        # Do NOT log JWT tokens or passwords
    }
    
    # Write to structured log (JSON) for later analysis
    # Example: logger.info("email_delivery", extra=log_entry)
    pass
```

---

## 7. API Keys and Secret Management

### 7.1 Never in Source Code or Git

| ✅ OK | ❌ Never |
|------|----------|
| Render dashboard secret store | API keys in .env files |
| Render dashboard secret store | API keys in frontend bundles |
| Render dashboard secret store | API keys in GitHub commits |
| Environment variables at deployment | API keys hardcoded in Python |
| Secret management interface | API keys in reports or chat |

### 7.2 Required Secret Variables

| Variable | Source | Used By |
|----------|--------|---------|
| `RESEND_API_KEY` | Resend dashboard → Secret Management | Email sending (`notifications.py`) |
| `EMAIL_SENDER` | Resend verified sender | Email sending (`notifications.py`) |
| `EMAIL_PROVIDER` | Render dashboard | Provider selection (`notifications.py`) |
| `PRIVACY_CONTACT_EMAIL` | Render dashboard | Privacy API responses |
| `JWT_SECRET_KEY` | Render (auto-generated) | JWT signing (`auth.py`) |
| `DATABASE_URL` | Render PostgreSQL service | Database connection (`database.py`) |
| `FRONTEND_ORIGINS` | Render dashboard | CORS configuration (`main.py`) |
| `REDIS_URL` | Render Valkey service | Rate limiting (`rate_limiting.py`) |

### 7.3 Secret Variable Naming Convention

- Use UPPER_SNAKE_CASE for all environment variables
- Prefix provider-specific keys with provider name: `RESEND_API_KEY`, not just `API_KEY`
- Keep `sync: false` in render.yaml so secrets stay in dashboard, not in code
- Never commit `.env` files (already gitignored)

---

## 8. Mock Provider and Integration Tests

### 8.1 Before External Delivery

**Do not send real user emails without owner approval.** Instead:

#### 8.1.1 Mock Resend API in Tests

```python
# tests/test_email_mock.py
import pytest
from unittest.mock import patch, MagicMock

@patch("backend.app.notifications.requests.post")
def test_email_send_via_resend_api(mock_post):
    """Test email sending without actually sending emails."""
    # Mock Resend API response
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "id": "email_12345",
        "status": "sent"
    }
    mock_post.return_value = mock_response
    
    from backend.app.notifications import send_email_notification
    
    result = send_email_notification(
        to_email="test@example.com",
        subject="Test subject",
        template_name="welcome",
        context={"name": "Test User"}
    )
    
    # Verify API was called with correct parameters
    mock_post.assert_called_once()
    call_kwargs = mock_post.call_args[1]
    assert "Authorization" in call_kwargs["headers"]
    assert call_kwargs["headers"]["Authorization"].startswith("Bearer ")
    assert call_kwargs["json"]["to"] == ["test@example.com"]
    assert call_kwargs["json"]["subject"] == "Test subject"
    
    # Verify no actual email was sent
    print("✓ Email send tested without sending (mocked)")
```

#### 8.1.2 Integration Test Structure

```python
# tests/test_email_integration.py
import pytest
from backend.app.notifications import send_email_notification

@pytest.mark.integration
def test_email_send_integration():
    """Integration test - requires mock Resend API key."""
    import os
    os.environ["EMAIL_PROVIDER"] = "resend"
    os.environ["RESEND_API_KEY"] = "test-key-mock-only"
    os.environ["EMAIL_SENDER"] = "SmartSpend AI <no-reply@smartspend.ai>"
    
    with patch("backend.app.notifications.requests.post") as mock_post:
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"id": "email_test", "status": "sent"}
        mock_post.return_value = mock_response
        
        result = send_email_notification(
            to_email="user@test.com",
            subject="Test",
            template_name="test",
            context={"key": "value"}
        )
        
        mock_post.assert_called_once()
        print("✓ Integration test passed (mocked)")
```

---

## 8. Owner Action Tracker — Email Provider

| Action | Reason | Service/Dashboard | Cost |
|--------|--------|-------------------|------|
| Create Resend account | Required for email delivery | <https://resend.com> | Free tier: 3,000/month |
| Verify sender domain | Required for deliverability | Resend dashboard → Domains | None |
| Add TXT DNS record | Domain verification | DNS provider (GoDaddy/Route53/Cloudflare) | None |
| Configure RESEND_API_KEY secret | Required for email sending | Render dashboard → Secrets | None (free tier) |
| Configure EMAIL_SENDER secret | Required for email identity | Render dashboard → Secrets | None |
| Owner approval for email testing | Required before sending test emails | Owner | None |
| Run mock integration tests | Verify code works without sending | Local development | None |
| Switch to production sender | When moving from staging to production | Resend dashboard | Included in free tier initially |

---

## 9. Summary — Email Provider Integration Status

| Item | Status | Notes |
|------|--------|-------|
| Email workflow identified | ✅ Complete | 8 features requiring email |
| Provider selected | ✅ Recommended: Resend | HTTPS API only; works within Render restrictions |
| Free tier assessment | ✅ Sufficient | 3,000/month > expected staging volume |
| DNS verification steps | ✅ Documented | TXT record for Resend domain verification |
| Code changes prepared | ✅ Prepared | `notifications.py` update ready |
| Mock tests prepared | ✅ Prepared | Integration test structure documented |
| Owner approval required | ⚠️ PENDING | Before any real emails are sent |
| Production deployment | ❌ Blocked | Awaiting owner approval and infrastructure |

---

*This document was prepared for the autonomous engineering mission. 
Email provider integration should only proceed after owner approval. 
Mock tests can be run immediately without owner approval.*