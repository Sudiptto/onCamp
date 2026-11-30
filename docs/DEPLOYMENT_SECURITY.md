# Secure Deployment Guide

This document covers critical security settings for production deployments on Azure and other platforms.

## Table of Contents
1. [Environment Variables](#environment-variables)
2. [Azure App Service Configuration](#azure-app-service-configuration)
3. [Rate Limiting Setup](#rate-limiting-setup)
4. [Autoscaling Configuration](#autoscaling-configuration)
5. [Monitoring & Alerts](#monitoring--alerts)
6. [Troubleshooting](#troubleshooting)

---

## Environment Variables

All of these must be set in production. The app will fail to start if critical ones are missing.

### CRITICAL - Must be set or app won't start

| Variable | Value | Purpose |
|----------|-------|---------|
| `APP_ENV` | `production` | Enables production security checks |
| `TRUST_PROXY` | `1` | **CRITICAL**: Without this, every visitor looks like Azure's ingress IP, breaking rate limiting |
| `SECRET_KEY` | 32+ random characters (hex) | Signs session cookies; must not be public |
| `DATABASE_URL` | PostgreSQL connection string | Production database (required for production) |
| `RATELIMIT_STORAGE_URI` | `redis://...` | Shared rate limit store across replicas |

### Production Recommended

| Variable | Suggested Value | Purpose |
|----------|-----------------|---------|
| `RATELIMIT_ENABLED` | `1` | Enable rate limiting |
| `RATELIMIT_DEFAULT` | `60 per minute` | Default per-IP limit (down from development 120) |
| `MAX_CONTENT_LENGTH` | `65536` | Max request body (64 KB prevents resource exhaustion) |
| `GOOGLE_CLIENT_ID` | Your OAuth client ID | Google sign-in |
| `CORS_ORIGINS` | Your frontend domain | Only allow your own site |
| `SESSION_COOKIE_SAMESITE` | `Strict` | CSRF protection (default: Lax) |
| `GUNICORN_WORKERS` | `4` (or CPU core count) | Concurrency level |

### Example Production `.env`

```bash
APP_ENV=production
TRUST_PROXY=1
SECRET_KEY=<64-character hex string>
DATABASE_URL=postgresql://user:pass@host:5432/oncamp
RATELIMIT_STORAGE_URI=redis://user:pass@cache.redis.cache.windows.net:6379/0?ssl=True
RATELIMIT_ENABLED=1
RATELIMIT_DEFAULT=60 per minute
GOOGLE_CLIENT_ID=<your-client-id>.apps.googleusercontent.com
CORS_ORIGINS=https://yourfrontend.com
GUNICORN_WORKERS=4
```

---

## Azure App Service Configuration

### 1. Set Environment Variables in Azure Portal

Navigate to **App Service → Configuration → Application settings** and add all variables from above.

**DO NOT** commit secrets to git. Use Azure Key Vault for `SECRET_KEY`, `DATABASE_URL`, etc., and reference them like:
```
@Microsoft.KeyVault(SecretUri=https://vault.azure.com/secrets/secret-name/version)
```

### 2. Enable TRUST_PROXY (CRITICAL FOR RATE LIMITING)

This is non-negotiable. Without it:
- Every visitor appears as the same IP (Azure's ingress IP)
- One user hitting the rate limit blocks everyone
- Your app becomes its own DoS attacker

```bash
# In Azure Portal:
# Configuration → Application settings → Add new setting
TRUST_PROXY=1
```

### 3. Configure SSL/TLS

- Enable HTTPS only (redirect HTTP → HTTPS)
- Use HTTPS for all API calls
- The app automatically sends HSTS header on HTTPS connections

### 4. Enable Authentication (Optional but Recommended)

For OAuth callback URL protection, configure Azure App Service Authentication:
- **Provider**: Google OAuth 2.0
- **Allowed external redirect URLs**: `https://yourapp.azurewebsites.net/api/auth/google`

---

## Rate Limiting Setup

### Without Redis (Development Only)

Rate limits are stored in process memory. This means:
- Limits reset when the app restarts
- Each replica counts separately
- 2 replicas × 60 req/min = 120 req/min actual limit
- Easily bypassed by IP rotation (IPv6 gives infinite addresses)

The app logs a warning but won't fail. Good for dev, not production.

### With Redis (Production Required)

#### Azure Cache for Redis

1. **Create a cache instance** in Azure Portal:
   - Pricing tier: Basic (C0) is fine for small apps; scale up if you grow
   - Configure firewall to allow your App Service
   - Enable SSL

2. **Get the connection string**:
   - Azure Portal → Redis Cache → Access Keys
   - Copy the "Primary connection string"

3. **Set the environment variable**:
   ```bash
   RATELIMIT_STORAGE_URI=redis://user:password@hostname.redis.cache.windows.net:6379/0?ssl=True
   ```
   (Note the `?ssl=True` at the end for Azure's TLS requirement)

4. **Test the connection**:
   ```bash
   # In a local dev shell, before deploying
   redis-cli -h hostname.redis.cache.windows.net -p 6379 -a password --tls ping
   # Should respond: PONG
   ```

#### Self-Hosted Redis (AWS, GCP, or VPS)

Same as above, but your connection string will look like:
```bash
RATELIMIT_STORAGE_URI=redis://user:password@redis-host.example.com:6379/0
```

#### Rate Limit Behavior

- **Default**: 60 requests per minute per IP
- **Events endpoints** (`/api/events`, `/api/events/filter`, `/api/events/archive`): 30 requests per minute (expensive queries)
- **Burst protection**: The rate limiter uses token bucket; hitting the limit gives a 429 error
- **Reset period**: 1 minute (limits reset after 60 seconds of compliance)

---

## Autoscaling Configuration

Autoscaling can drain your budget if configured wrongly. A flood doesn't bring you down—it scales you up and burns credits.

### Safe Autoscaling Settings

In Azure Portal → **App Service Plan → Scale out (App Service Plan)**:

| Setting | Value | Reason |
|---------|-------|--------|
| Minimum instances | 1 | No point scaling below 1 |
| Maximum instances | 3-5 | Prevents budget drain (each instance costs money) |
| Scale out threshold (CPU) | 70% | When to add replicas |
| Scale down threshold (CPU) | 30% | When to remove replicas |
| Scale down wait | 5-10 minutes | Don't thrash; give time to settle |

**NEVER set max instances > 10** unless you've explicitly budgeted for it.

### Monitoring Autoscaling

Watch for these warning signs:
- Constant scaling up (usually means a buggy client polling hard)
- CPU spiking to 100% (rate limiter isn't working, or traffic is real)
- Request queue growing unbounded (increase workers per instance)

If you see these, check:
1. Rate limiter is working (`RATELIMIT_ENABLED=1`)
2. Redis is reachable (`RATELIMIT_STORAGE_URI` valid)
3. `TRUST_PROXY=1` is set (rate limiter uses correct IP)
4. Logs for security events (look for repeated IPs)

---

## Monitoring & Alerts

### Azure Application Insights

The app logs security events to `oncamp.security`. In Application Insights:

1. Create a **Custom Metric** query:
   ```kusto
   customEvents
   | where name == "security_event"
   | summarize Count=count() by tostring(customDimensions.event)
   | render columnchart
   ```

2. Set up alerts:
   - **Alert Rule**: If `rate_limited` count > 100 in 5 minutes → email/SMS
   - **Alert Rule**: If `request_too_large` count > 10 in 5 minutes → email/SMS
   - **Alert Rule**: If 503 errors > 10% of requests → scale up or investigate

### Log Parsing

Security events are logged as:
```
security_event=<event> path=<path> ip=<ip> key1=value1 key2=value2
```

Events to watch:
- `rate_limited`: Someone hit the per-minute limit
- `request_too_large`: Oversized payload attempted
- `auth_failure`: Failed Google sign-in attempt

### Production Logging

Never log tokens, cookies, or request bodies. The code only logs:
- Event type
- Route path
- Client IP
- Counts/metrics

This is privacy-safe and can be shared with security audits.

---

## Troubleshooting

### App Won't Start - "TRUST_PROXY is not 1"

**Problem**: The app refuses to start in production without `TRUST_PROXY=1`.

**Solution**:
1. Go to Azure Portal → App Service → Configuration
2. Add `TRUST_PROXY=1` to Application settings
3. Restart the app

**Why**: Without it, every visitor is the same IP (Azure ingress), making rate limiting attack the wrong IP.

### App Won't Start - "Rate limits are kept in process memory"

**Problem**: The app starts but logs a warning: "Rate limits are kept in process memory."

**Solution**:
1. Create or access your Azure Cache for Redis
2. Set `RATELIMIT_STORAGE_URI` to your Redis connection string
3. The app will use shared rate limiting across all replicas

**Why**: In-memory limits reset on restart and don't work with multiple replicas.

### Rate Limiting Not Working - Everyone Gets 429

**Problem**: Legitimate users get "Too many requests" errors too fast.

**Root causes**:
1. `TRUST_PROXY=1` not set → everyone is same IP
2. `RATELIMIT_STORAGE_URI` pointing to unreachable Redis
3. Very short time window in test (rate limiter only resets after 60 seconds)

**Diagnosis**:
```bash
# Check App Service logs (Azure Portal → Log stream)
# Look for "TRUST_PROXY" warnings
# Look for "Rate limits are kept in process memory"
# Look for Redis connection errors
```

### High CPU / Autoscaling Thrashing

**Problem**: App scales up rapidly, then down, repeatedly. Budget draining.

**Root causes**:
1. Expensive database query without index
2. Poorly configured autoscaling thresholds
3. Real traffic spike (legitimate users)

**Diagnosis**:
```bash
# Check logs for slow queries
# Check if rate limiter is blocking (should be 429, not 503)
# If 503s, restart to clear memory leak
```

---

## Checklist for Production Deployment

- [ ] `APP_ENV=production` set in Azure
- [ ] `TRUST_PROXY=1` set in Azure
- [ ] `SECRET_KEY` set (32+ characters, never in git)
- [ ] `DATABASE_URL` pointing to production PostgreSQL
- [ ] `RATELIMIT_STORAGE_URI` pointing to working Redis instance
- [ ] All `CORS_ORIGINS` updated to production frontend domain
- [ ] HTTPS enforced (redirect HTTP → HTTPS)
- [ ] Autoscaling: max instances ≤ 5
- [ ] Application Insights alerts configured
- [ ] Rate limiting tested with curl/load test
- [ ] Logs checked for security warnings
