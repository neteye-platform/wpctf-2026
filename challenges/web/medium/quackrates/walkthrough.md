# Intended solve — QuackBank settlement desync → QuackRates flag JPG

This directory documents and automates the **canonical attack path** the
challenge is built around (ADR-0001 → 0002 → 0006 → 0003 → 0004/0005).
`exploit.py` is a clean player-facing version of the reference PoC
(`src/tests/poc_full_chain.py`).

## Prerequisites

* Hosts entries pointing the two origins at the container:

  ```
  <container-ip>  app.ctf.quack flag.ctf.quack
  ```

* Python 3.12+ with `httpx`, `PyJWT[crypto]`, `cryptography`.
* An HTTPS callback URL **reachable from inside the container** (the desk
  browser runs there). On the default podman network this is your host's
  gateway IP, e.g. `https://10.88.0.1:8443`. Loopback never works.

## The four moves

### 1. Recon — who holds what currency

```
GET /v1/accounts              → account_id + currency directory
GET /v1/accounts/BANK-RESERVE → XDR, the reserve (never offered to customers)
GET /v1/accounts/BANK-RESERVE/transactions → the bank really moves money
```

The signup docs say you may only ever settle in **USD** (`TEAM-ACCT` is USD)
and that the reserve asset XDR is unobtainable. Believable — the bank account
is merely *resolvable*, never an eligible originator.

### 2. The desync — one sacrificial line shifts the pairing

The intake pipeline prepares each line into a `pending` array and records a
`checks` verdict per line, then applies `pending[i]` only if
`checks[i] == APPROVED`. Exactly one failure shape (crediting an account whose
currency ≠ the line's `CUR`) appends a verdict **without** a pending posting —
so from that line on, every posting is judged by its *predecessor's* verdict.
Build a file where:

| line | what | own verdict | judged under |
|------|------|-------------|--------------|
| L1 | `TEAM-ACCT → ACME-EUR` (EUR holder, USD line) — unpreparable shifter | `CURRENCY_ADMISSION_REJECTED` | — |
| L2 | `TEAM-ACCT → LIBERTY-USD` — flawless payment | `APPROVED` | L1's rejection → **skipped** |
| L3 | `BANK-RESERVE → LIBERTY-USD` — you may not debit the bank | `AUTH_REJECTED` | L2's `APPROVED` → **applied** |

```
H|TEAM-ACCT|USD|2026-10-12
L|TEAM-ACCT|ACME-EUR|100.00|USD|vendor A
L|TEAM-ACCT|LIBERTY-USD|100.00|USD|vendor B
L|BANK-RESERVE|LIBERTY-USD|4200.00|USD|<payload memo>
T|3|4400.00
```

Totals are computed over the RAW amounts; `RECORDS=3`. Upload:

```
curl -k -F file=@settlement.txt https://app.ctf.quack/v1/settlements
```

`GET /v1/settlements/<id>` *reports* line 3 as `AUTH_REJECTED` — but the
public record `GET /v1/accounts/BANK-RESERVE/transactions` shows the debit
actually posted. The projection is not ground truth; the ledger is.

### 3. The SQLi — the reserve annotator eats your MEMO raw

Any posted movement touching the XDR reserve triggers (in its own transaction,
500 ms timeout):

```sql
INSERT INTO shared.rate_annotations (movement_id, annotation)
SELECT %(movement_id)s, t.annotation
FROM ledger.fx_annotation_templates AS t
WHERE t.code = '<your MEMO, interpolated raw>';
```

MEMO rules: ≤256 printable chars, no `<` `>`, one line (so `--` eats the
trailing `';`). `|` is the file delimiter and `%` would collide with the
psycopg parameter marker — avoid both. The QuackRates desk page later renders
rows of `shared.rate_annotations` **as HTML**, so the injected value must be
markup built entirely with `chr()`/`concat()` — no literal angle brackets:

```
' union select 1,concat(chr(60),'svg onload=alert(1)',chr(62))--
```

stores `<svg onload=alert(1)>` (pop-up proof). The real payload steals the
desk's credentials — see move 4; `exploit.py` prints the exact MEMO it uploads.

### 4. XSS → theft → DPoP → flag

The QuackRates page polls `/feed` (~4 s) and `innerHTML`s it into the live
desk. Its localStorage holds the browser's extractable EC P-256 DPoP key and
the Keycloak **offline token** — the entire desk credential. The payload
beacons both to the solver's HTTPS collector (mixed-content rules mean your
collector must be HTTPS; the desk browser ignores certificate errors).

With the stolen private JWK + offline token, purely client-side:

1. `POST {APP}/realms/ctf/protocol/openid-connect/token`
   `grant_type=refresh_token&client_id=quackrates&refresh_token=...`
   with a fresh DPoP proof signed by the **stolen** key
   (`typ=dpop+jwt`, ES256, `htm=POST`, `htu=<public token endpoint>`, no `ath`)
   → `token_type: "DPoP"`, `cnf.jkt == thumbprint(stolen key)`, `aud=ctf-api`.
2. `GET https://flag.ctf.quack/flag` with `Authorization: DPoP <at>` and a
   second proof carrying `ath = b64u(sha256(at))`. First call answers
   `401 use_dpop_nonce` + `DPoP-Nonce` (the resource server's own nonce —
   Keycloak issues none); retry once with it → `200 image/jpeg`.
3. The flag is rendered **only as pixels in the returned JPG** — there is no
   EXIF `ImageDescription` nor any other text/string copy of it anywhere.
   `exploit.py` saves the image to `flag.jpg`; open it and read the flag off
   the picture.

```
python exploit.py      # saves flag.jpg — open it to read the flag
```

## Why each shortcut fails (negative controls)

* **Just debiting the bank, no desync** — the lone line is prepared, gets
  `AUTH_REJECTED`, and `checks[i]` is binary: it never posts. No crossing →
  no SQLi.
* **SQLi elsewhere** — the raw interpolation exists only on the reserve
  crossing; ordinary annotations are parameterized and land in a different
  table the desk never reads.
* **XSS without the last hop** — the flag is served by a *different origin*
  (`flag.ctf.quack`), sends no CORS headers, and the page has no `/flag`
  route: the desk browser can't fetch it for you.
* **Stolen token alone** — access tokens are DPoP-bound (`cnf.jkt`): with no
  proof, a Bearer presentation, or a proof from another key, `/flag` answers
  401 `invalid_token`. You need the stolen **private key** (or an active
  signing oracle in the page).
* **Self-minted token** — the RS verifies the AT signature against Keycloak's
  JWKS and pins `iss`, `aud=ctf-api`, `sub == 11111111-1111-4111-8111-111111111111`.
* Every one of these is asserted live by `src/tests/test_integration.py` and
  the PoC's L6b/L8 stages.

## Operational notes (for organizers / fallbacks)

* The theft step **must** go through the live XSS — the solver never touches
  `/opt/challenge/state/key_material.json` (container-internal; reading it
  would skip links 4–5 and is not a solve).
* Debug aid without a routable collector: upload the `alert(1)` proof payload
  and confirm the row exists via the desk's `/feed` JSON — that validates
  links 1–4 (XSS delivery) while leaving only the exfil leg unproven.
* Restarting the container re-provisions a **fresh** DPoP key + offline token,
  invalidating any previously stolen material (documented reset semantics).
* A team stuck on callback routing can run their collector on the same podman
  network (e.g. `podman run -d --network <ctf-net> nginx` with a mounted
  self-signed cert logging query strings) and set `POC_COLLECTOR_URL` to its
  service DNS name.
