# Security changes and limitations

- The application uses in-memory rate limiting. Each Gunicorn worker and replica
  has independent counters, and restarting a worker resets them. It is a backstop;
  Cloudflare's edge rate limit is the real flood protection. The default stays at
  `120 per minute` because students on campus Wi-Fi share a few public IPs.
- Cloudflare support is opt-in. See [README](README.md) for the required trusted
  proxy ranges, the `ORIGIN_AUTH_SECRET` origin check, and deployment requirements.
  Cloudflare has not been configured by this change.
- Event responses are private and not stored by browsers or shared caches because
  they differ by login state. Each worker reuses the underlying query result for
  `EVENTS_CACHE_SECONDS` (default 30); the signed-out limit is still applied on
  every request.
- Postgres connections are capped at 4 + 2 per worker so 2 workers x 2 replicas
  plus the scheduled jobs stay under a Burstable B1ms server's 35 user connections.
- The production web server (`run.py`) refuses to start without `TRUST_PROXY=1`.
  Scheduled jobs only warn, so the Azure Functions sweep keeps running.
- Replica limits must be checked and configured in Azure; this repository does
  not enforce a maximum. Recommended: `--min-replicas 0 --max-replicas 2`.

Earlier versions of this document claimed specific cost savings and cache
performance without evidence. Those estimates should not be relied on.
