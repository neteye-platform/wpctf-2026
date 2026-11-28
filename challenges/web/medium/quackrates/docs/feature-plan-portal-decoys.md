# Implementation Plan — QuackBank Ledger Portal + Decoy Surface

**Audience:** an orchestrating model that will delegate to `@fixer` (backend/config)
and `@designer` (frontend) to implement this. Follow it top-to-bottom. Every task
lists exact files, contracts, guardrails, and acceptance criteria.

**Scope (approved):** Item 1 (Ledger web UI, designer-led), Item 2 (decoy search),
Item 4 (settlement history + richer receipt), Item 6 (ops/marketing noise pages).
**Deferred:** Item 7 (settlement UX niceties) — not now.

**Goal:** make the challenge feel like a realistically-used bank app and add
plausible decoy attack surface, **without changing the exploit chain or its
difficulty**. These features hide the real weak points; they must never add a new
real one or an easier path.

---

## 0. TL;DR work graph

- **Lane A — `@fixer` (backend/config), start immediately.** New Caddy route, two
  new JSON read endpoints, static-serving module, noise routes, tests. All in NEW
  modules; the only edit to an existing file is two `include_router(...)` lines
  appended to `ledger/app/main.py` plus one Caddy matcher.
- **Lane B — `@designer` (frontend), start immediately, in parallel.** Static HTML
  pages + CSS + a safe vanilla-JS client that consumes the API contract in §4.
- **Lane C — docs, after A+B land.** ADR-0007 recording the decision; run `just dist`.

Lanes A and B are independent because the API contract (§4) is fixed in this doc.
Integration happens when A3 serves B's files. Verify (§8) after both land.

---

## 1. HARD INVARIANTS — do not break (the challenge solution)

The five real weak points and the load-bearing facts. **None may change.**

1. **Ledger verdict↔posting index desync** — `ledger/app/pipeline.py` (phases 2/3).
   Do not touch `pipeline.py`, `parser.py`, `currency.py`.
2. **Reserve-annotator raw SQLi** — `ledger/app/annotate.py` (the ONLY real SQLi
   sink) and `db.py::raw_psycopg_connection`. Do not touch.
3. **Stored XSS via `/feed` `innerHTML`, no CSP** — `quackrates/backend.py`,
   `quackrates/page/app.js` (sink at `app.js` feed render). Do not touch the
   `quackrates/` service at all.
4. **DPoP-bound flag** — `resource_server/*`, `keycloak/*`. Do not touch.
5. **Browser-as-credential-store** — `quackrates/driver.py`, `quackrates/provision.py`.
   Do not touch.

Additional load-bearing facts:

- **The desk page MUST stay at `app.ctf.quack/`.** `driver.py` navigates the
  Playwright browser to `https://app.ctf.quack/` (the catch-all → `quackrates:8003`).
  The portal gets a NEW prefix (`/bank`); it never displaces `/`.
- **Only one XSS sink may exist.** Every portal view that shows MEMO / account /
  settlement / user-supplied data MUST render it as **text** (DOM `textContent` or
  `createElement`), never `innerHTML` of untrusted data. Do NOT add a CSP anywhere.
- **No new raw SQL.** Every new query uses SQLAlchemy ORM / bound parameters. The
  decoy search is deliberately *safe* (parameterized) — that is the whole point.
- **No new endpoint** may read or return the flag, DPoP material, Keycloak secrets,
  or anything from the `keycloak` DB. New endpoints use the existing `ledger_app`
  role via `app.db.make_session()` and read only `ledger.*` public data.
- **Ground truth is already public** (`/v1/accounts/{id}/transactions`); the decoy
  search exposes nothing new, it only re-shapes public data.

---

## 2. Coordination note (concurrent editor)

Another agent is reworking **docstring comments** across this codebase. To avoid
conflicts:

- Put all new logic in **new modules** (`ledger/app/ui.py`, `ledger/app/reads.py`).
- The ONLY edit to an existing Python file is appending two `app.include_router(...)`
  lines near the end of `ledger/app/main.py` (just before the `if __name__` block).
  If that edit conflicts, re-apply just those two lines.
- Do not reflow or rewrite docstrings in existing files.

---

## 3. Shared architecture decisions

### 3.1 Routing (one new Caddy matcher)
Add to `src/caddy/Caddyfile` inside the `app.ctf.quack { ... }` block, **before** the
final catch-all `handle { ... }` (after the `/feed*` matcher):

```
	@portal path /bank /bank/* /robots.txt /status
	handle @portal {
		reverse_proxy ledger:8001 {
			header_up Host {host}
			header_up X-Forwarded-Host {host}
		}
	}
```

Rationale: `/` stays the desk page; the portal + noise live under `/bank` (plus
root-level `/robots.txt` and `/status` for realism). No other Caddy change.

### 3.2 Ledger serving
- New module `ledger/app/ui.py`: an `APIRouter` that serves portal HTML pages and
  static assets (CSS/JS) and the noise routes. Serve files with
  `fastapi.responses.FileResponse` / `HTMLResponse`, mirroring
  `quackrates/backend.py` (`PAGE_DIR = Path(__file__).resolve().parent / "page"`).
- **PATH-TRAVERSAL SAFETY (mandatory — see §1; this process runs as root and the
  FLAG + state files are on this filesystem).** Static/asset serving MUST NOT pass
  a URL segment into a filesystem path. Required pattern: keep a fixed allowlist of
  asset filenames, OR resolve and confine every request:
  ```python
  STATIC_DIR = (Path(__file__).resolve().parent / "static").resolve()
  target = (STATIC_DIR / name).resolve()
  if not target.is_relative_to(STATIC_DIR) or not target.is_file():
      raise HTTPException(404)
  ```
  Reject any segment containing `..`, `%2e`, NUL, or an absolute path after decode.
  The `static/` dir must contain ONLY public assets (no symlinks out). Pre-launch,
  run the traversal probes in §8 against `ui.py` (`/bank/static/....//....//proc/self/environ`,
  `...//opt/challenge/state/dpop_material.json`).
- New module `ledger/app/reads.py`: an `APIRouter` with the new JSON read endpoints
  (§4). Uses `Depends(get_session)` exactly like existing routes.
- `ledger/app/main.py`: append
  ```python
  from app.reads import router as reads_router
  from app.ui import router as ui_router
  app.include_router(reads_router)
  app.include_router(ui_router)
  ```
  (imports may go at top with the others if the docstring agent isn't mid-edit; the
  two `include_router` calls must be after `app = FastAPI(...)`).

### 3.3 Static layout (ships automatically)
- `src/ledger/app/page/` — `*.html` page shells.
- `src/ledger/app/static/` — `portal.css`, `portal.js`, and any assets.
- No Dockerfile change: `Dockerfile` already does `COPY ledger/ /opt/challenge/ledger/`
  recursively, so these dirs ship. No `requirements.txt` change (no new deps).

### 3.4 Frontend model (keeps XSS impossible in the portal)
The portal is a **thin client**: static HTML shells + `portal.js` that `fetch()`es
the `/v1` JSON (same origin, `app.ctf.quack`) and renders into the DOM using
`document.createElement` + `textContent` only. **Never** assign `innerHTML` from
fetched data. Static chrome (nav, headings) may be literal HTML in the `.html` files.

---

## 4. API CONTRACT (what `portal.js` consumes)

### Existing endpoints (unchanged — reuse as-is)
- `GET /v1/accounts` → `[{account_id, currency}]`
- `GET /v1/accounts/{id}` → `{account_id, currency, display_name}`
- `GET /v1/accounts/{id}/transactions` → `[{movement_id, settlement_id, debit_account, credit_account, amount, currency, memo, created_at}]`
- `POST /v1/settlements` (multipart, field `file`) → `{settlement_id, status}`
- `GET /v1/settlements/{id}` → `{settlement_id, originator, currency, file_date, submitted_at, status, lines:[{line_no, verdict, detail}]}`
- `GET /v1/docs` → `text/plain`
- `GET /v1/health` → `{status, service}`

### New endpoints (Lane A builds in `reads.py`)

**`GET /v1/settlements?limit=100`  (Item 4)**
- Returns recent settlements, newest first:
  `[{settlement_id, originator, currency, file_date, submitted_at, status}]`
- ORM: `select(Settlement).order_by(Settlement.submitted_at.desc()).limit(limit)`.
- `limit` clamped to `1..200` (default 100). Projection metadata only — NOT ground
  truth; do not join movements.

**`GET /v1/transactions/search`  (Item 2 — the decoy)**
- Query params (all optional): `account` (str), `q` (str, memo substring),
  `currency` (str), `limit` (int, default 100, clamp 1..200).
- ORM, fully parameterized (bound params only), e.g.:
  ```python
  stmt = select(Movement)
  if account:  stmt = stmt.where((Movement.debit_account == account) | (Movement.credit_account == account))
  if currency: stmt = stmt.where(Movement.currency == currency)
  if q:        stmt = stmt.where(Movement.memo.ilike(f"%{q}%"))   # bound param — NOT string-built SQL
  stmt = stmt.order_by(Movement.movement_id).limit(limit)
  ```
- Returns the same movement shape as `/v1/accounts/{id}/transactions`.
- **Guardrail:** this looks like an injectable search but is parameterized. It must
  never interpolate input into SQL text and never touch `shared.*` or the annotator.

**(Optional) `GET /v1/accounts/search?q=`** — parameterized account filter. Only add
if the designer wants a server-backed account search; otherwise filter client-side.

---

## 5. Per-item specification

### Item 1 — Ledger portal UI (designer-led; fixer serves)
Pages under `/bank` (each a static `.html` shell + `portal.js` behavior). Route →
file → data source → content:

| Route | File | Data | Notes |
|---|---|---|---|
| `/bank` | `page/index.html` | static + `/v1/health` | Landing/dashboard: QuackBank branding, nav, service blurb. |
| `/bank/accounts` | `page/accounts.html` | `GET /v1/accounts` (+ `/{id}` for display_name) | Directory table. |
| `/bank/transactions` | `page/transactions.html` | `GET /v1/accounts/{id}/transactions` and `GET /v1/transactions/search` | Public record browser + the decoy search box (Item 2). MEMO via `textContent`. |
| `/bank/submit` | `page/submit.html` | `POST /v1/settlements` | Upload form (multipart, field `file`); show returned `{settlement_id, status}` + link to receipt. Include the example file from `/v1/docs`. |
| `/bank/settlements` | `page/settlements.html` | `GET /v1/settlements` | History list (Item 4); each row links to receipt. |
| `/bank/receipt` (e.g. `/bank/receipt?id=N`) | `page/receipt.html` | `GET /v1/settlements/{id}` | Per-line verdict receipt. Label it clearly as the processing receipt. |
| `/bank/docs` | `page/docs.html` | `GET /v1/docs` | Render the plaintext doc inside `<pre>` via `textContent`. |

Design intent (designer's taste): the lore is brass/granite, "nothing to hide,"
est. 1873. Cohesive nav/header across pages, readable tables, a tidy upload form.
Keep copy grounded; orchestrator reviews copy afterward.

**Escaping rule (critical):** all dynamic cell values (`memo`, account ids,
amounts, verdicts, details, dates) are inserted with `textContent` /
`createElement`. No `innerHTML` of fetched data anywhere.

### Item 2 — Decoy search (parameterized, safe)
- Backend: `GET /v1/transactions/search` (§4). Parameterized ORM only.
- UI: a search bar on `/bank/transactions` (fields: account, memo `q`, currency).
- **Decoy purpose:** draws SQLi hunters to an obvious-but-safe search, away from the
  real hidden reserve-annotator sink. It must be provably safe.

### Item 4 — Settlement history + richer receipt
- Backend: `GET /v1/settlements` (§4).
- UI: `/bank/settlements` list + `/bank/receipt` detail page. Reinforces the verdict
  projection as "the official receipt" — more noise around the desync. Still
  projection-only; never exposes movements as if authoritative.

### Item 6 — Ops / marketing noise
- `/bank/about` (`page/about.html`): "Nothing to hide" marketing/lore page. Static.
- `/bank/api-docs` (`page/api-docs.html`): styled public-API reference listing ONLY
  the public `/v1` surface (same info as `/v1/docs`). Re-advertises the JSON API as
  "the" surface (decoy). No internal hosts/ports, no non-public routes.
- `/robots.txt`: served by `ui.py` as `text/plain`. Include a few plausible
  dead-end `Disallow:` entries that 404 and do NOT hint the real chain, e.g.:
  ```
  User-agent: *
  Disallow: /bank/admin
  Disallow: /internal
  Disallow: /backup
  ```
- `/status` (`page/status.html` or JSON→rendered): human-friendly status board;
  tiles for Ledger / Rates / Desk showing "operational" (may call `/v1/health`).
  No secrets, no internal hostnames/ports.

**Guardrail:** none of these may reveal the flag origin specifics, real admin, DPoP,
Keycloak internals, or the exploit path. Decoys point only to harmless dead-ends.

---

## 6. Delegation playbook (ready-to-send prompts)

Launch Lane A and Lane B **in parallel, background**. Reconcile both, then Lane C.

### 6.1 `@fixer` — Lane A (backend/config)
> Context: CTF challenge at `challenges/web/medium/quackrates`. Read this plan:
> `docs/feature-plan-portal-decoys.md` (§1 invariants, §3 architecture, §4 contract,
> §5 items 2/4/6, §9 redaction). Implement backend + config only; do NOT touch
> `pipeline.py`, `parser.py`, `annotate.py`, `currency.py`, `db.py`, or anything in
> `quackrates/`, `resource_server/`, `keycloak/`, or `driver.py`/`provision.py`.
> Tasks:
> 1. Add the `@portal` Caddy matcher (§3.1) to `src/caddy/Caddyfile`.
> 2. Create `src/ledger/app/reads.py` with `GET /v1/settlements` and
>    `GET /v1/transactions/search` exactly per §4 (parameterized ORM only).
> 3. Create `src/ledger/app/ui.py` serving the portal pages from
>    `src/ledger/app/page/*.html`, static assets from `src/ledger/app/static/`,
>    plus `/robots.txt` and `/status` (§5 item 6). Use FileResponse/HTMLResponse.
> 4. Append the two `include_router` lines to `src/ledger/app/main.py` (§3.2).
> 5. Add tests in `src/tests/` (§8): decoy search is injection-safe, settlement
>    list shape, portal routes return 200, search reflects `<`/quotes safely.
> Create placeholder `page/*.html` only if designer files are absent (designer owns
> final markup). Follow §9 comment/redaction rules. Acceptance: see §8.

### 6.2 `@designer` — Lane B (frontend)
> Context: CTF challenge at `challenges/web/medium/quackrates`. Read
> `docs/feature-plan-portal-decoys.md` (§4 API contract, §5 items 1/2/4/6, §3.4 the
> safe-rendering model, §9 redaction). Build the QuackBank Ledger portal frontend:
> `src/ledger/app/page/*.html` (index, accounts, transactions, submit, settlements,
> receipt, docs, about, api-docs, status) + `src/ledger/app/static/portal.css` +
> `src/ledger/app/static/portal.js`. The JS fetches the `/v1` JSON (same origin) and
> renders via `createElement`/`textContent` ONLY — never `innerHTML` of fetched data
> (hard security requirement). Include the decoy search bar (Item 2) on the
> transactions page. Aesthetic: QuackBank, est. 1873, brass/granite, "nothing to
> hide"; cohesive nav/header, readable tables, tidy upload form. Do not add a CSP
> meta tag. Keep HTML/CSS comments neutral (they ship to players verbatim — see §9).
> Acceptance: pages render against the contract; no `innerHTML` of dynamic data.

### 6.3 Optional `@oracle` review
After A+B land, optionally ask `@oracle` to confirm no new injectable path and that
the exploit chain is untouched.

---

## 7. Build / serving sanity

- `Dockerfile` `COPY ledger/ /opt/challenge/ledger/` already ships `page/`+`static/`.
- No new Python deps → no `requirements.txt` change.
- Supervisord/entrypoint unchanged (ledger already runs on 8001).

---

## 8. Verification checklist (run after A+B)

Functional:
- `GET /bank`, `/bank/accounts`, `/bank/transactions`, `/bank/submit`,
  `/bank/settlements`, `/bank/receipt?id=1`, `/bank/docs`, `/bank/about`,
  `/bank/api-docs`, `/status`, `/robots.txt` all return 200 (or 404-free) via Caddy.
- `GET app.ctf.quack/` still serves the **QuackRates desk page** (unchanged).
- `GET /v1/settlements` returns newest-first list; `GET /v1/transactions/search`
  filters correctly.

Security (decoys are safe):
- Search injection probes return safe results, never an error that reveals SQL and
  never all-rows-bypass: e.g. `q=' OR '1'='1`, `q=%27`, `q=%`, `account='; DROP`.
  Assert parameterization (results consistent with literal substring match).
- Portal renders a reflected `<`/`"`/`'` in search input and any memo as **text**
  (inspect DOM: no element injection). Confirm no `innerHTML` of data in `portal.js`.
- No portal/endpoint returns flag, DPoP, or Keycloak data.

Chain intact (must still pass):
- `src/tests/` suite passes (`pytest` in the test harness):
  `test_ledger_desync.py`, `test_dpop.py`, `test_integration.py`, `poc_full_chain.py`.
- End-to-end `exploit.py` still retrieves the flag JPG against a built container.

Packaging:
- Run `just dist`. Verify: `dist/ledger/app/page/*`, `dist/ledger/app/static/*`,
  `dist/caddy/Caddyfile` with the `@portal` matcher all present; the flag is redacted;
  **no spoilers in shipped `.html`/`.css` comments** (they are NOT auto-stripped);
  any JS maintainer note uses a `//R#` full-line marker and is gone from `dist`.
- Regenerate `quackrates.zip` if the build does so.

---

## 9. Redaction & comment rules for NEW files (from AGENTS.md)

- `.py`: every `#` comment is stripped from `dist`; **docstrings are kept** — keep
  docstrings spoiler-free. Put implementation/maintainer notes in `#` comments.
- `.js`: only **full-line** comments at column 0 starting `//R#` are stripped. Any
  maintainer/spoiler note in JS must be a `//R#` line; ordinary `//`/`/* */`
  comments SHIP to players.
- `.html` / `.css`: **no marker support** — comments ship verbatim and cannot be
  auto-stripped. Put NO spoilers in them; keep them neutral or omit.
- Never rely on comments to hide anything; the flag is redacted separately.

---

## 10. Lane C — docs & rollback

- **ADR-0007** (`docs/adr/0007-ledger-portal-and-decoy-surface.md`): record the
  decision — add a ledger web portal + decoy search + settlement history + noise
  pages to add realism/decoys **without** altering the chain; list the invariants in
  §1 as constraints; note escaping + parameterization as the properties that keep the
  single XSS/SQLi sinks unique. Follow `docs/adr-template.md`.
- **Rollback:** all changes are additive — delete `ui.py`, `reads.py`,
  `page/`, `static/`, the two `main.py` lines, and the `@portal` Caddy matcher.
