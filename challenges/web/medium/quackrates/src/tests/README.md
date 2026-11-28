# tests/

Integration PoCs and regression tests for the challenge. Two tiers:

| file | tier | needs |
|------|------|-------|
| `test_ledger_desync.py` | unit/integration (ledger lane) | disposable Postgres (`LEDGER_TEST_DATABASE_URL`) |
| `test_dpop.py` | unit (DPoP validation matrix) | nothing |
| `test_quackrates.py` | unit (feed sink / driver) | nothing |
| `poc_helpers.py` | shared live-instance toolkit: DPoP proof minting (mirror of `quackrates/provision.py` / `resource_server/app/auth.py`), payload MEMO builder, HTTPS exfil collector, EXIF reader | `httpx`, `PyJWT`, `cryptography` |
| `poc_full_chain.py` | **live end-to-end solve** (canonical intended path) | running container + browser driver |
| `test_integration.py` | **live negative controls** (G2/ADR-0004 validation) | running container |
| `conftest.py` | shared fixtures (ledger DB lane) | — |

Unit-tier tests run per service lane (both services use a package named
`app`; run separate pytest invocations per lane — see P2 notes).

## Live tier — what the runner must provide

1. **Container up** (all services + QuackRates Playwright driver rendering the
   desk page; wait until provisioning completed).
2. **Hosts entries** on the machine running the tests:

   ```
   <container-ip>  app.ctf.quack flag.ctf.quack
   ```

3. **TLS**: everything is `verify=False` by default (Caddy internal CA).
   The assertions under test are DPoP possession / token authenticity, not
   channel TLS, so this weakens nothing; install the CA
   (`/opt/challenge/state/caddy-internal-ca.crt`) and set `POC_TLS_VERIFY=1`
   to be strict.
4. **Env** (all optional, defaults shown):

   ```
   APP_BASE=https://app.ctf.quack          FLAG_BASE=https://flag.ctf.quack
   TEAM_ACCT=TEAM-ACCT                    POC_CLIENT_ID=quackrates
   POC_EXPECTED_SUB=11111111-1111-4111-8111-111111111111
   POC_EXPECTED_AUD=ctf-api
   ```

   The live tests **skip cleanly** when `APP_BASE`/`FLAG_BASE` health
   endpoints are unreachable.

## Negative controls — `test_integration.py`

```
cd src && pytest tests/test_integration.py -v
```

1. rogue RSA-self-signed token (+ perfect matching DPoP proof) rejected 401
   `invalid_token` by BOTH `/flag` and `/rates` → RS verifies AT signatures
   against the live Keycloak JWKS wiring;
2. token without proof / as Bearer / proven by a foreign key → 401 →
   stolen-token-alone is worthless;
3. flag origin emits no ACAO for the app origin (preflight + GET) and the app
   origin has no `/flag` route → the desk page cannot read the flag.

## Full-chain PoC — `poc_full_chain.py`

Runs the entire intended solve against the live instance: recon → desync
upload (reported-`AUTH_REJECTED` bank debit proven applied via the public
record) → reserve SQLi → **live XSS credential theft into a self-hosted
HTTPS collector started by the script** (never from
`key_material.json`) → offline-token refresh signed by the stolen key →
`GET /flag` with ath + `use_dpop_nonce` retry → JPEG saved, flag extracted
from EXIF `ImageDescription` and printed. Plus real-token negative controls
(no proof / Bearer / wrong key) and the cross-origin checks.

The collector binds `0.0.0.0:8443` with an ephemeral self-signed cert (the
desk Chromium runs `--ignore-certificate-errors`). Its advertised URL must be
routable **from inside the container** — set it to your host-gateway IP:

```
cd src
POC_COLLECTOR_URL=https://<host-ip-reachable-from-container>:8443 \
  python tests/poc_full_chain.py            # or: pytest tests/poc_full_chain.py -s
```

Useful knobs: `POC_EXFIL_TIMEOUT_SECONDS` (30), `POC_COLLECTOR_BIND/PORT`,
`POC_VERBOSE=1` (collector access log), `POC_SAVE_FLAG` (default
`flag_poc.jpg`), `POC_EXPECTED_FLAG` (equality assert).

Fails loudly with a `[L<n>]` tag identifying the broken link. Note it MUTATES
the instance (uploads a settlement, injects a feed row that keeps re-firing
every ~4 s until the movement ages out of the top-20 feed window) — run it on
a per-team disposable instance.

The equivalent player-facing solver lives in `../solve/` (with the manual
walkthrough README).
