# ADR-0005: Caddy reverse proxy with separate application and flag origins

- **Status:** Accepted
- **Date:** 2026-09-28
- **Deciders:** Challenge owner
- **Component:** Challenge deployment — Caddy reverse proxy and public origins
- **Impact:** Challenge-wide

## TL;DR

> In the context of publishing the QuackRates workload and protected JPG endpoint on distinct browser origins without depending on backend ports or final hostnames, we considered direct port exposure and path-based routing on one origin. Because paths on one host are not origin separation, we chose Caddy as the single reverse-proxy boundary: it publishes an application origin and a distinct flag origin and preserves enough request information for DPoP URL validation. Accepted downside: deployed services must reconstruct their public URL correctly and clients must trust Caddy’s private CA when test hostnames are used.

## Context

[`ADR-0004`](./0004-multi-service-exploit-chain.md) requires the QuackRates application and the protected flag endpoint to be reachable through different origins. Paths such as `https://example.test/rates` and `https://example.test/flag` remain one origin and do not create the intended browser separation. The challenge needs stable, human-readable URLs such as an application host and a flag host, while final hostnames and the deployment environment remain deployment configuration.

DPoP makes the reverse-proxy configuration load-bearing: a resource-server proof is bound to the exact `htm` and `htu` of the externally issued request. Validating against a backend-local URL rather than the public URL would reject legitimate requests.

## System Context / Component Relationships

**Boundary:** the Caddy deployment boundary that terminates client traffic and forwards it to the QuackRates/application stack and the flag resource backend. Authentication and authorization remain owned by the services behind Caddy.

| Other component or boundary | Relationship to scoped component | Interface and direction of data, control, or trust |
|---|---|---|
| Browser or player tooling | Upstream | `client → Caddy`: requests one of the two public origins; the final flag request may be made by non-browser tooling |
| QuackRates/application backend | Scope depends on it | `Caddy → application backend`: forwards the QuackRates page, Keycloak token endpoint, and rate API |
| Flag resource backend | Scope depends on it | `Caddy → flag backend`: forwards only requests addressed to the flag origin |
| DNS or local host entries | Scope depends on it | `resolver → Caddy`: maps configured public hostnames to the challenge deployment |
| TLS trust store | Scope depends on it | `client → Caddy`: trusts the configured public certificate or Caddy’s internal CA for private test hostnames |

## Decision

**Caddy will be the sole reverse-proxy boundary for the challenge stack, exposing at least two distinct origins: one application origin and one flag origin.**

- The application origin serves the QuackRates page, Keycloak, and the rate API. The flag origin serves only the protected JPG endpoint. Exact hostnames are deployment parameters and are not fixed by this decision.
- Caddy terminates client TLS and forwards requests to the appropriate internal service. A path under the application origin is not an acceptable substitute for the separate flag origin.
- Caddy forwards standard proxy metadata while preserving the public scheme and host. Backends must construct the `htu` compared during DPoP validation from that public request URL, not from the internal proxy-to-backend URL.
- The flag origin retains its DPoP protection independently of Caddy. Its CORS policy remains outside the normal flag solve: direct tooling such as `curl` is permitted and is not governed by CORS.
- For a self-contained local challenge, Caddy’s internal CA may issue certificates for the configured test hostnames; a deployed instance may use a public or challenge-managed certificate instead.

## Alternatives Considered

| Option | Why it was not chosen |
|---|---|
| `https://host/rates` and `https://host/flag` | Both paths share one origin, so a QuackRates-page script has the same origin relationship to both |
| Direct backend ports as the public interface | It works but makes host and port part of the challenge topology and gives every service its own TLS and CORS surface |
| Application code guessing its external URL | It couples correctness to deployment details and can validate a different URL from the one DPoP signed |
| Traefik or Nginx | Functionally possible, but Caddy was selected for its concise hostname routing and built-in certificate provisioning |

## Consequences

- **Positive:** the two required origins are valid, readable URLs; backend ports stay private; TLS terminates once; and Caddy provides a single place to configure local test certificates and routing.
- **Negative / trade-offs:** Caddy becomes a required deployment dependency; misconfigured forwarding headers can break DPoP `htu` validation; local clients must trust Caddy’s root CA when private hostnames are used.
- **Follow-ups:** choose final hostnames, DNS/local host resolution, and certificate trust distribution under topic *instance topology*.

## Validation / How This Is Verified

- **Method:** run the Caddy topology in disposable integration fixtures, testing it with a Playwright context and `curl` clients.
- **Pass condition / evidence:** two configured hostnames resolve to distinct origins through Caddy; the application and flag backends are not publicly exposed; QuackRates can reach Keycloak and the rate API; a browser page on the application origin cannot read the flag origin; a correctly signed `curl` request reaches the flag backend through Caddy and receives the JPG; proof validation succeeds using the public `htm` and `htu`, and a proof signed for the backend URL fails. Evidence recorded in the implementation commit carrying the trailer `Implements ADR-0005`.

## Sources / Prior Art

- Caddy’s standard reverse-proxy and automatic-TLS behavior is documented at [Caddy — Automatic HTTPS](https://caddyserver.com/docs/automatic-https) and [Caddy — `reverse_proxy`](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy).

## References / More Information

- **Code/configuration/test:** implemented by [`Caddyfile`](../../src/caddy/Caddyfile) (host-routed `app.ctf.quack` / `flag.ctf.quack` origins, forwarded headers) and [`urls.py`](../../src/resource_server/app/urls.py) (public-`htu` reconstruction from X-Forwarded-Proto/Host). Verified by [`test_integration.py`](../../src/tests/test_integration.py) (flag origin emits no `Access-Control-Allow-Origin` for the app origin; app origin has no `/flag` route) and by [`poc_full_chain.py`](../../src/tests/poc_full_chain.py) (cross-origin control stage).
- **Related ADRs:** [`ADR-0003`](./0003-quackrates-dpop-bound-offline-browser-access.md), [`ADR-0004`](./0004-multi-service-exploit-chain.md)
- **CVE/advisory:** None
- **Write-up:** None
