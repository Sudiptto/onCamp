# Security Fixes: Concurrency, Rate Limiting, and DoS Prevention

## Issues & Solutions

### 1. **Limited Concurrency: 1 Worker × 4 Threads**
**Risk**: A single script holding 4 connections takes down the entire site. A small botnet can easily overwhelm the server.

**Current Configuration** (Dockerfile):
```dockerfile
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "run:app"]
```

**Solution**:
- Scale up workers to match available CPU cores: `--workers 4` for 4-core instances
- Keep threads at 4 for Flask's thread safety (each worker has its own Python interpreter)
- Use environment variable for flexibility
- In Azure: set auto-scale to maintain 2-3 replicas minimum to handle failures

**Implementation**:
- Update Dockerfile to use environment-based worker count
- Document recommended settings per machine type
- Add health checks to auto-restart crashed replicas

---

### 2. **Weak Rate Limiter: In-Memory, Per-Replica**
**Risk**: 
- Resets on every restart → crash = instant attack window
- Each replica counts separately → `2 replicas × 120 req/min = 240 req/min` per IP
- IPv6 rotation makes per-IP limits ineffective
- 120 req/min is easy to bypass for simple scrapers

**Current Configuration** (config.py):
```python
RATELIMIT_STORAGE_URI = os.getenv("RATELIMIT_STORAGE_URI", "memory://")
RATELIMIT_DEFAULT = os.getenv("RATELIMIT_DEFAULT", "120 per minute")
```

**Current Warning** (__init__.py):
```python
if app.config.get("RATELIMIT_STORAGE_URI", "").startswith("memory://"):
    logging.getLogger(__name__).warning(
        "Rate limits are kept in process memory. They reset on restart..."
    )
```

**Solution**:
1. **Shared Storage** (Required for production):
   - Use Redis/Azure Cache for Redis (shared across all replicas)
   - Falls back to in-memory in development with warnings
   
2. **Stronger Limits**:
   - Reduce default from 120 to 60 requests/minute
   - Add per-endpoint limits: `/api/events` = 30 req/min (expensive), others 60 req/min
   - Add burst limit: max 10 requests per 10 seconds
   - Block for 1 hour after hitting limit (configurable)
   
3. **IPv6-aware limiting**:
   - Extract first /32 of IPv6 (or /64 for broader blocking)
   - Use `X-Forwarded-For` header (requires TRUST_PROXY=1)

**Implementation**:
- Add Redis connection support with fallback warnings
- Create tiered rate limits by endpoint cost
- Add fail-open behavior if Redis is unavailable

---

### 3. **TRUST_PROXY Not Set in Azure**
**Risk**: 
- Without `TRUST_PROXY=1`, every visitor appears as the same IP (Azure's ingress IP)
- One user hitting the limit blocks everyone
- Your rate limiter becomes the attack vector

**Current State**:
- Code warns about this but can't verify it's actually set
- Azure deployment may not have this environment variable

**Solution**:
1. **Azure Configuration**:
   - Ensure `TRUST_PROXY=1` is set in App Service environment variables
   - Add validation that fails hard in production if not set
   
2. **ProxyFix Hardening**:
   - Current: `x_for=1, x_proto=1` (use 1 header only)
   - This is correct—only trust the immediate reverse proxy, not chains

**Implementation**:
- In production, raise an exception if TRUST_PROXY ≠ "1"
- Document as a critical deployment requirement

---

### 4. **Expensive /api/events Endpoint: Can't Be Cached**
**Risk**: 
- Joins 2 tables, filters, formats every upcoming event
- Marked `private` + `Vary: Cookie` → browsers + CDNs can't cache
- Scales badly as event count grows
- Logged-out users always hit the full query

**Current Implementation** (routes.py):
```python
def _events_response(events, range_key):
    # ...
    response.headers["Vary"] = "Cookie"
    response.headers["Cache-Control"] = "private"
    return response
```

**Solution**:
1. **Split Responses**:
   - `/api/events` → public response (no login check needed) cached for 5 minutes
   - Add `/api/events/full` for logged-in users with extended dates (cached 1 minute)
   
2. **Caching Strategy**:
   - Logged-out response: 5-min public cache
   - Logged-in response: 1-min private cache (varies by user)
   - Use `Vary: Accept-Encoding` only, not Cookie
   
3. **Database Optimization**:
   - Add index: `(start_time, is_active)` on events/archived_events
   - Consider pagination for large date ranges
   
4. **Response Reduction**:
   - Don't send full response if nothing changed (return 304 or 204)
   - Use ETag header for cache validation

**Implementation**:
- Refactor events response logic to separate public/private paths
- Add appropriate cache headers
- Add database indexes

---

### 5. **Autoscaling DoS: $200 Credit Drain Risk**
**Risk**: 
- If max replica count is high (default often 10+), a flood scales you up
- Each replica costs money
- You run out of budget before servers stabilize
- DDoS intentionally drains credits instead of causing downtime

**Current Risk**: Not visible in code, but Azure configuration issue.

**Solution**:
1. **Autoscaling Limits**:
   - Set max replicas to 3-5 (not 10+)
   - Set scale-down aggressively (5 minutes to remove idle replicas)
   - Add budget alerts in Azure

2. **Request Throttling First** (before scaling):
   - Rate limiter should reject before autoscaler triggers
   - Fail fast on global overload (503 Service Unavailable)

**Implementation**:
- Document recommended Azure autoscaling config
- Add overload detection: if queue depth or 503s spike, circuit-break new requests

---

## Priority Order

1. **CRITICAL**: TRUST_PROXY validation in production
2. **CRITICAL**: Switch to Redis for rate limiting
3. **CRITICAL**: Increase concurrency (workers)
4. **HIGH**: Split `/api/events` caching strategy
5. **HIGH**: Per-endpoint rate limits
6. **MEDIUM**: Database indexes for event queries
7. **MEDIUM**: Azure autoscaling documentation

---

## Testing Strategy

- Load test: 500 concurrent connections, mixed workload
- IP rotation: verify per-IP limits hold
- Redis failover: verify graceful fallback with warnings
- IPv6: verify /32 extraction works
- Cache validation: verify public/private cache headers
