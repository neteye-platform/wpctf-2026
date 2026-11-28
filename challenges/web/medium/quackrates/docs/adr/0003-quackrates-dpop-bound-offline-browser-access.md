# ADR-0003: DPoP-bound offline access for the QuackRates browser client

- **Status:** Accepted
- **Date:** 2026-09-11
- **Deciders:** Challenge owner
- **Component:** `quackrates` browser client, Keycloak authorization server, and rate resource server
- **Impact:** Cross-component

## TL;DR

> In the context of giving a public Python/Playwright QuackRates client durable access to protected rate data while keeping a stolen JWT unusable, we considered a browser login flow and a non-extractable key. Because the challenge requires credential theft to be possible but replay to be impossible without proof of possession, we chose a container-startup-generated DPoP key and a Keycloak offline token issued to a single provisioned non-admin QuackRates principal on a version-pinned Keycloak server, with the mandatory server nonce enforced by the resource server rather than by Keycloak.

## Context

QuackRates reads work from the ledger's shared database and includes data from it in its rate requests. The ledger SQLi therefore lets a player place content in a table QuackRates consumes, and the content reaches the rendered QuackRates page. That stored-XSS surface can access the client's browser state.

QuackRates must call a rate API protected by OAuth 2.0, and a separate resource-server endpoint must hold the JPG flag without being part of QuackRates' normal workload. A stolen access token alone must not succeed at either Keycloak or the resource server.

## System Context / Component Relationships

**Boundary:** QuackRates' browser credential handling, Keycloak token issuance, and the resource-server proof and CORS policies. The ledger ingestion defects are governed by [`ADR-0001`](./0001-ledger-settlement-ingestion-desync.md) and [`ADR-0002`](./0002-beneficiary-currency-admission.md); the ledger SQLi and shared rate-feed XSS sink are governed by [`ADR-0006`](./0006-reserve-annotation-sqli-and-rate-feed-xss-sink.md).

| Other component or boundary | Relationship to scoped component | Interface and direction of data, control, or trust |
|---|---|---|
| Players | Upstream | `players → ledger → shared database → QuackRates`: SQLi-written content becomes browser-rendered content and the intended stored-XSS payload |
| Shared database | Upstream | `ledger → QuackRates`: QuackRates trusts rows selected for rate synchronization and displays values from them |
| Keycloak | Scope depends on it | `QuackRates ↔ Keycloak`: DPoP-bound offline-token exchanges for DPoP-bound access tokens |
| Rate resource server | Scope depends on it | `QuackRates → rate API`: rate requests present the access token and a fresh, separately minted DPoP proof |
| Flag resource endpoint | Depends on scope | `resource server → player`: protected JPG endpoint; QuackRates does not normally call it, and the QuackRates browser origin cannot read it |
| Player browser or tooling | Downstream consumer | `player → Keycloak and flag endpoint`: uses a stolen offline token and private key to mint valid fresh proofs; CORS is not treated as protection here |

## Decision Drivers

1. Possession of the DPoP private key must be required for both token refresh and protected resource use.
2. The offline credential must survive the instance's challenge window without a browser login flow.
3. The browser-held key is intentionally extractable through the intended XSS, making the key—not the JWT—the exploitable secret.
4. The flag endpoint must remain outside the QuackRates page's readable CORS scope while its legitimate rate workload still works.

## Decision

**QuackRates will use a Keycloak offline token bound to a browser-held DPoP private key, with route-scoped CORS separating its normal rate access from the protected flag image.**

- QuackRates is a public OAuth client implemented by a Python automation script using Playwright. It reads synchronization data from the shared database and renders attacker-influenceable values from that data.
- The application container provisions its OAuth material at startup, after Keycloak and the shared database are ready but before QuackRates begins its normal rate workload: it deletes any persisted DPoP private-key file, writes a freshly generated key to local storage, and authenticates to Keycloak using bootstrap credentials read from a local file inside the container. The resulting offline token is bound to that newly generated key; the old key file is never reused.
- Keycloak holds exactly two identities: one canonical Keycloak administrator whose randomly generated password is consumed only during startup provisioning and is never used again afterwards, and exactly one non-admin QuackRates principal. That sole principal is the only subject of QuackRates' offline token, and its `sub` claim is a fixed value shared with the resource-server policy as a deployment parameter. There is no player-facing Keycloak user-creation surface, and no additional principals are created during the challenge window.
- QuackRates stores the offline token and the extractable DPoP private key where its browser context can use them. The offline token is a Keycloak refresh credential, not an access JWT and not sent to the resource server.
- The authorization server is Keycloak, pinned to version `26.8.0`. After startup provisioning, steady-state operation uses only offline-token-to-access-token exchanges; no browser authorization-code flow occurs.
- For each request to Keycloak or the rate API, QuackRates constructs the applicable DPoP proof. The browser does not automatically sign arbitrary application requests.
- Keycloak validates the proof JWT itself and binds the issued token to the proof key: key type and signature, `htm`, `htu`, `iat` freshness, and `jti` replay prevention. The resource server additionally verifies the access token's authenticity — its signature against Keycloak's published signing keys, or authenticated introspection — and enforces key binding to the access token's `cnf.jkt`, `ath` binding, `htm`, `htu`, `iat` freshness, `jti` replay prevention, and a server nonce. The server nonce is issued and enforced by the resource server; Keycloak neither issues nor validates a DPoP nonce in the native support selected here. Flag-endpoint authorization verifies the access token's authenticity against Keycloak's signing keys and validates its issuer, audience, and expiry, requires its `sub` claim to equal the configured fixed value of the sole QuackRates principal, and applies the same proof checks: DPoP key binding to `cnf.jkt`, `ath` binding, `htm`, `htu`, `iat` freshness, `jti` replay prevention, and the resource-server-issued server nonce.
- Let `N` be QuackRates' rate-request interval. It uses the current access token while valid; if expired, it exchanges the offline token before the request. The access-token lifetime must satisfy `2N < lifetime < 3N`, while the offline-session idle timeout must exceed `3N`. In the reference example, `N = 30s`, lifetime is `70s`, and idle timeout is `120s` (the implemented realm instead sets `offlineSessionIdleTimeout: 31536000` — far more than `3N`, so the offline session does not expire for the lifetime of the instance); the third request, around `90s`, performs the refresh.
- Keycloak's Offline Session Max Limited setting is disabled, so the offline session has no fixed maximum lifespan and does not expire for the lifetime of the instance. Only using the offline token at the token endpoint resets its idle activity; ordinary resource-server requests do not. Keycloak refresh-token revocation and rotation are disabled for this credential: the stored offline token remains valid and is reused for every periodic exchange, which exists solely to obtain an access token and avoid the idle timeout.
- The QuackRates browser origin's CORS grant covers Keycloak's token endpoint and the rate API only. It must permit the `DPoP` request header and, where required, expose the server nonce; the rate API must likewise permit `Authorization` and `DPoP`. The flag endpoint does not grant the QuackRates origin, so its required custom headers cannot cross that boundary. DPoP validation remains mandatory on that endpoint.
- The intended durable solve is to exfiltrate the offline token and private key and mint fresh proofs independently. An active XSS that correctly constructs a valid, fresh, request-specific proof is an accepted equivalent solve: DPoP signing is not automatic, and the player must still construct and issue the request. The enforceable invariant is that a token alone is insufficient—a valid proof bound to the key is required—not the particular route used to obtain that proof.

## Alternatives Considered

| Option | Why it was not chosen |
|---|---|
| Runtime authorization-code flow | QuackRates needs durable unattended operation and does not need an interactive login surface |
| A static or bearer-only access token | A stolen token would be directly reusable, eliminating the DPoP possession requirement |
| A non-extractable browser key | It would prevent the required theft-to-fresh-proof path |
| A global CORS denial for QuackRates' browser origin | Its legitimate Keycloak and rate-API calls would no longer work |
| CSP `img-src` as the separation mechanism | It can prevent image embedding but does not provide the needed endpoint-level cross-origin read separation for fetch requests |

## Consequences

- **Positive:** the JWT and token refresh are both unusable without the key; the intended credential theft is realistic; route-scoped CORS keeps the challenge path open while blocking only the in-page shortcut to the flag; the refresh schedule is deterministic and observable.
- **Negative / trade-offs:** the browser is not a secure credential store; the Keycloak offline-session idle-timeout setting must be validated operationally; a resource server must correctly perform every proof check, or the intended protection is misleadingly weakened.
- **Follow-ups:** None.

## Validation / How This Is Verified

- **Method:** unit and integration tests against disposable fixtures, plus non-mutating health checks for live services. Destructive end-to-end startup, token-exchange, credential-extraction, proof-forgery, and flag-access checks run only against fixtures.
- **Pass condition / evidence:** startup always deletes any persisted DPoP key file, generates and binds a new key/offline-token pair, and never reuses the old key; a startup or integration happy-path test proves the provisioned QuackRates principal obtains a DPoP-bound access token and refreshes it, and that the token's `sub` matches the configured fixed value at every step; the flag endpoint rejects a token whose signature does not verify against Keycloak's keys (for example an attacker-minted token) and one whose `sub` differs from that value; repeated exchanges reuse the same offline token without revocation or rotation for the lifetime of the instance, which has no fixed maximum lifespan; Keycloak rejects malformed or replayed token proofs; the resource server rejects an absent, mismatched, stale, nonce-invalid, or replayed proof; the stolen offline token/key pair and the XSS signing-oracle path each yield a fresh access token and valid flag proof; QuackRates' page cannot read the flag endpoint through CORS; QuackRates refreshes around the third `N` interval in the reference configuration. Evidence recorded in the implementation commit carrying the trailer `Implements ADR-0003`.

## Sources / Prior Art

- RFC 9449 defines DPoP proofs and proof validation: [IETF RFC 9449 — OAuth 2.0 Demonstrating Proof of Possession](https://www.rfc-editor.org/rfc/rfc9449)
- Keycloak's supported DPoP configuration is described in [Keycloak — Official Support for DPoP in Keycloak 26.4](https://www.keycloak.org/2025/10/dpop-support-26-4); this deployment pins Keycloak to version `26.8.0`, which includes that supported DPoP feature
- Keycloak's offline-token idle and maximum-lifetime behavior is documented in [Keycloak — Offline access](https://www.keycloak.org/docs/latest/server_admin/#_offline-access)

## References / More Information

- **Code/configuration/test:** implemented by [`dpop.py`](../../src/resource_server/app/dpop.py), [`token.py`](../../src/resource_server/app/token.py), [`nonce.py`](../../src/resource_server/app/nonce.py), [`urls.py`](../../src/resource_server/app/urls.py), [`main.py`](../../src/resource_server/app/main.py), [`config.py`](../../src/resource_server/app/config.py) (resource server: full RFC 9449 checklist + RS-owned nonce), [`ctf-realm.json`](../../src/keycloak/realm/ctf-realm.json) (frozen realm: DPoP-bound public client, offline session settings, fixed principal), and [`provision.py`](../../src/quackrates/provision.py), [`driver.py`](../../src/quackrates/driver.py), [`backend.py`](../../src/quackrates/backend.py), [`app.js`](../../src/quackrates/page/app.js) (startup provisioning, localStorage handoff, in-browser proof signing). Verified by [`test_dpop.py`](../../src/tests/test_dpop.py) (validation matrix), [`test_integration.py`](../../src/tests/test_integration.py) (rogue-signed token rejected via real JWKS wiring; token-without-key insufficient; cross-origin flag read blocked), and [`poc_full_chain.py`](../../src/tests/poc_full_chain.py) (live theft of key + offline token → fresh proofs → flag).
- **Related ADRs:** [`ADR-0001`](./0001-ledger-settlement-ingestion-desync.md), [`ADR-0002`](./0002-beneficiary-currency-admission.md), [`ADR-0004`](./0004-multi-service-exploit-chain.md), [`ADR-0005`](./0005-caddy-two-origin-reverse-proxy.md), [`ADR-0006`](./0006-reserve-annotation-sqli-and-rate-feed-xss-sink.md)
- **CVE/advisory:** None
