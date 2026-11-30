# CCNY discovery migration and cost ledger

Pilot date: 2026-11-30 UTC. Seed: [@usgccny](https://www.instagram.com/usgccny/).
This is a local, read-only comparison; it did not sync clubs or change the
database. No event extraction was run. Counts are snapshots and may change.

## Pipeline and migration status

The semester pipeline resolves the seed, paginates its **following** graph,
filters out private accounts, classifies candidates with DeepSeek, then syncs
approved clubs. Activity is determined from the newest post. The scheduled
coordinated sweep already uses one Lurk post-page fetch for both activity and
event extraction; the legacy standalone activity checker still uses Hiker.

Lurk's documented Instagram API has profile and similar-profile endpoints,
but no following-list endpoint. Similar profiles are Instagram suggestions,
not the accounts followed by the seed. Consequently, replacing the discovery
source with suggestions would change coverage and is not a drop-in migration.
Production discovery and the legacy activity checker were not changed.

## First-stage live results

| Provider | Operation | Result | Measured cost |
| --- | --- | --- | --- |
| Lurk | Profile | Public CCNY Student Government account; 284 following reported | 1 credit |
| Lurk | Similar profiles | 0 suggestions returned | 1 credit |
| Lurk | Similar profiles, retry | 0 suggestions returned again; the result may have been cached | 1 credit |
| Lurk | Public following URL via web fetch | 502 upstream error on all 3 automatic attempts | No charge reported; 5xx documented as free |
| Lurk | Public following URL via web render | 502 upstream error on all 3 automatic attempts; CAPTCHA disabled, 1-credit cap | No charge reported; 5xx documented as free |
| Hiker | Resolve seed and fetch first following page | 193 accounts: 184 public, 9 private; another cursor exists | Balance fell by 2 requests across the two data calls and two balance checks |

Totals for this pilot: **3 reported Lurk credits and 2 Hiker request units** measured;
**0 DeepSeek calls or tokens**. A balance delta is an aggregate, not proof of
the individual cost of each Hiker endpoint. No other usage during the interval
was verified. The Hiker page is incomplete: do not infer the final number of
accounts or clubs from the first page, or assume the profile count matches a
fully paginated result. An empty suggestion list is not proof of no clubs or of
the reason suggestions are empty.

## Pricing and trade-offs

Prices below are published list prices checked 2026-11-30, not the account's
actual contract or a bill. Credits and requests are different units.

- Lurk profile, similar profiles, and user posts: 1 credit per call. The
  published Pro pack is $39 for 42,000 credits, approximately $0.000929 per
  credit; Growth is $295 for 500,000, $0.00059 per credit. Three credits are
  approximately $0.00279 or $0.00177 respectively, excluding grants and free
  credits. Cached provider responses cost the same. A platform-checked
  `not_found` can be charged; invalid parameters, authentication/balance
  rejections, rate limits and 5xx errors are documented as free.
- Hiker publishes rates of $1 per 1,000 requests on its popular plan and
  $0.60 per 1,000 at volume. At those illustrative rates, two request units
  are $0.002 or $0.0012. The actual account tier and per-endpoint prices
  must be confirmed before treating this as actual spend. Its pricing page
  says 400/403/404 responses can be charged and 50x errors are not charged.
- These figures do **not** establish the cheaper discovery pipeline: the
  Lurk calls returned no following list while the Hiker traversal is not
  complete. The Lurk grant reduces out-of-pocket spend until exhausted but
  does not make the sources equivalent. DeepSeek classification, storage,
  retries, and subsequent activity checks are additional costs.
- For activity alone, a Lurk user-posts page normally costs 1 credit per
  club attempt; a single page supplies timestamps and can also be reused for
  event extraction. Private accounts and missing timestamps need handling,
  pinned posts can precede newer posts, and retries or later attempts may add
  cost. No CCNY activity requests were made in this pilot.

## Next stage

Ask Lurk whether it has a supported following-list endpoint not shown in the
public documentation, or choose a different discovery source. Web fetch and
render failed in this trial; that does not prove all web approaches impossible.
Any suggestion experiment must remain separate from the production
following-graph job; it cannot establish equivalent coverage without comparison
against a complete baseline. Measure page/request counts, classification tokens
and activity checks separately before comparing total costs. Avoid further
Hiker calls, database writes and event extraction until explicitly selected.

Sources: [Lurk Instagram endpoints](https://lurkapi.com/docs/instagram),
[similar profiles](https://lurkapi.com/docs/instagram/similar-profiles),
[profile](https://lurkapi.com/docs/instagram/profile),
[user posts](https://lurkapi.com/docs/instagram/user-posts),
[Lurk credits](https://lurkapi.com/docs#credits),
[Hiker pricing](https://hikerapi.com/pricing), and
[existing post-scan pilot](lurkapi-post-migration.md).
