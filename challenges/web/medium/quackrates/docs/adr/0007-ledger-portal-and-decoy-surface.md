# ADR-0007: Ledger web portal and decoy attack surface

- **Status:** Accepted
- **Date:** 2026-10-15
- **Deciders:** Challenge owner
- **Component:** `ledger` service HTTP surface and Caddy routing
- **Impact:** Cross-component

## TL;DR

> In the context of making the platform look like a realistically-used bank and diluting attacker attention on the real weak points, we considered extending the existing QuackRates desk page and adding a separate ledger web portal under a new `/bank` prefix. Because the exploit chain and its difficulty must not change at all, we chose additive-only portal pages, a deliberately parameterized decoy transaction search, settlement history views, and neutral noise routes, accepting extra maintained surface that must be held to one-XSS-sink and one-SQLi-sink invariants forever.

## Context

The challenge exposes five load-bearing weak points: the ledger verdict↔posting
desync ([`ADR-0001`](./0001-ledger-settlement-ingestion-desync.md)), the
beneficiary-currency admission gate ([`ADR-0002`](./0002-beneficiary-currency-admission.md)),
the DPoP-bound flag path ([`ADR-0003`](./0003-quackrates-dpop-bound-offline-browser-access.md)),
the multi-service chain ([`ADR-0004`](./0004-multi-service-exploit-chain.md)),
the two-origin Caddy boundary ([`ADR-0005`](./0005-caddy-two-origin-reverse-proxy.md)),
and the single SQLi/XSS sink pair
([`ADR-0006`](./0006-reserve-annotation-sqli-and-rate-feed-xss-sink.md)). The
public surface was thin JSON, which makes the hidden raw-SQL annotator and the
single `innerHTML` sink comparatively easy to locate.

The ledger already publishes ground-truth movements unauthenticated via
`/v1/accounts/{id}/transactions`, so re-shaping that same public data cannot
weaken the chain by disclosure. The desk page at `app.ctf.quack/` is load-bearing:
the in-container browser (driver) navigates there; it may never be displaced.

## System Context / Component Relationships

**Boundary:** `ledger`'s new page/static/read routes and the Caddy `@portal`
matcher. The ingestion pipeline, annotator, QuackRates desk page, resource
server, and Keycloak are outside this decision and unchanged.

| Other component or boundary | Relationship to scoped component | Interface and direction of data, control, or trust |
|---|---|---|
| Caddy (`app.ctf.quack`) | Upstream | `Caddy → ledger:8001`: `@portal` matcher forwards `/bank`, `/bank/*`, `/robots.txt`, `/status`; all other paths keep their existing handlers |
| `ledger` database (`ledger.*` only) | Scope depends on it | `reads → database`: SQLAlchemy ORM bound-parameter queries under the existing `ledger_app` role |
| Players' browsers | Depends on scope | `portal → players`: static HTML/CSS/JS consuming same-origin `/v1` JSON; dynamic values rendered only via `textContent`/`createElement` |
| `quackrates` desk page | Peer | Unchanged catch-all of `app.ctf.quack` remains the desk page and the XSS sink |

## Decision Drivers

1. Zero change to the exploit chain or its difficulty; rollback is deleting the
   added files, two `include_router` lines, and one matcher.
2. Exactly one XSS sink (QuackRates `/feed`) and one SQLi sink (reserve
   annotator) must remain provable properties, not conventions.
3. Decoys must be plausible bait (an obvious-but-safe search) that lead only to
   harmless dead-ends.
4. Static asset serving cannot accept a URL segment as a filesystem path
   unconditionally: this service runs as root on a filesystem holding the flag.

## Decision

**We will add an additive-only portal to the ledger service**: static page
shells and assets (`/bank*`), JSON reads `GET /v1/settlements` and
`GET /v1/transactions/search`, `/robots.txt` and `/status` noise routes, and a
Caddy `@portal` matcher placed after `@feed` and before the catch-all.

Invariants that bind this surface permanently:

- The portal renders all untrusted data as text (`textContent`/`createElement`
  only); no CSP is introduced anywhere, keeping the QuackRates `innerHTML` sink
  unique.
- Every portal query is ORM/bound-parameter — the decoy search mimics an
  injectable search while being provably safe; it reads only the already-public
  movement records.
- Static serving resolves and confines each path inside `static/` and rejects
  traversal, encoded traversal, NUL, and absolute segments.
- No portal route or page may reveal internal hosts, Keycloak/DPoP material, or
  the flag origin; noise routes 404 into dead ends.
- Portal search may re-shape only data that `/v1/accounts/{id}/transactions`
  already publishes publicly; it adds no new data class (all movement accounts
  appear in the account directory).

## Alternatives Considered

| Option | Why it was not chosen |
|---|---|
| Status quo (JSON-only ledger surface) | Fails the realism/decoy goal; real sinks stay easy to spot by absence of alternatives |
| Extend the QuackRates desk app with portal features | Displaces the load-bearing desk page and driver target; couples decoys to the XSS-sink service |
| Replace the catch-all with the portal at `/` | Breaks the driver navigation contract and moves the XSS sink's neighborhood |
| A second genuinely vulnerable decoy sink | Violates the single-sink uniqueness that keeps the intended chain the only chain |

## Consequences

- **Positive:** realistic multi-page bank app; SQLi hunters get a loud, safe
  target; the verdict projection gains an "official receipt" narrative that
  hides the desync in noise; ground truth exposure is unchanged.
- **Negative / trade-offs:** more maintained files; the XSS/SQLi uniqueness
  invariants must be respected by all future changes; decoy search can enumerate
  movements account-agnostically (same public rows, no new data class).
- **Follow-ups:** None.

## Validation / How This Is Verified

- **Method:** `src/tests/test_portal_reads.py` (injection probes asserted equal
  to bound-parameter `ILIKE` baselines; shape/order/clamp checks),
  `src/tests/test_portal_ui.py` (route 200s; traversal probes → 404), plus the
  untouched chain suite (`test_ledger_desync.py`, `test_dpop.py`,
  `poc_full_chain.py`) and the full-chain solve against the dist-built container.
- **Pass condition / evidence:** 132 passed / 8 live-stack-skipped on the
  combined suite; Caddy configuration valid with and without `#R#` stripping;
  end-to-end flag retrieval still succeeds after the feature.

## Sources / Prior Art

- `docs/feature-plan-portal-decoys.md` — approved implementation plan (§1
  invariants, §4 API contract, §8 verification) for this decision.

## References / More Information

- **Code/configuration/test:** `src/ledger/app/reads.py`, `src/ledger/app/ui.py`,
  `src/ledger/app/page/`, `src/ledger/app/static/portal.js`,
  `src/caddy/Caddyfile` (`@portal`), commit `77a0fd1`.
- **Related ADRs:** [`ADR-0001`](./0001-ledger-settlement-ingestion-desync.md),
  [`ADR-0002`](./0002-beneficiary-currency-admission.md),
  [`ADR-0004`](./0004-multi-service-exploit-chain.md),
  [`ADR-0005`](./0005-caddy-two-origin-reverse-proxy.md),
  [`ADR-0006`](./0006-reserve-annotation-sqli-and-rate-feed-xss-sink.md).
- **CVE/advisory:** None.
- **Write-up:** None.
