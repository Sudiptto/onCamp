# Security changes and limitations

- The application uses in-memory rate limiting. Each Gunicorn worker and replica
  has independent counters, and restarting a worker resets them.
- Cloudflare support is opt-in. See [README](README.md) for the required trusted
  proxy ranges, origin protection, and deployment requirements. Cloudflare has
  not been configured by this change.
- Event responses are private and not stored by caches because they differ by
  login state. No shared event cache or measured query savings are provided.
- Replica limits must be checked and configured in Azure; this repository does
  not enforce a maximum.

Earlier versions of this document claimed specific cost savings and cache
performance without evidence. Those estimates should not be relied on.
