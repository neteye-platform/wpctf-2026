# ADR-0006: Reserve-currency annotation SQLi and shared rate-feed XSS sink

- **Status:** Accepted
- **Date:** 2026-09-28
- **Deciders:** Challenge owner
- **Component:** `ledger` reserve annotation writer and shared rate feed
- **Impact:** Cross-component

## TL;DR

> In the context of connecting the reserve-currency conversion path to QuackRates’ stored-XSS sink, we considered a SELECT-only SQLi and direct concatenation into settlement data. Because the SQLi must create a row consumed by another service without stacked queries or privileged database features, we chose a raw PostgreSQL `INSERT ... SELECT` annotation writer into `shared.rate_annotations`, accepting that this intentionally exposes an internal rate feed as the XSS sink.

## Context

[`ADR-0001`](./0001-ledger-settlement-ingestion-desync.md) permits a reserve-currency movement only after the ingestion desync bypasses `DEBIT == ORIGINATOR`. [`ADR-0002`](./0002-beneficiary-currency-admission.md) makes reserve conversion reachable only through that bypass. [`ADR-0004`](./0004-multi-service-exploit-chain.md) requires the resulting SQLi to place content in a shared-database row that QuackRates consumes and renders in its browser.

A SQL injection does not automatically provide a write primitive. Requiring stacked SQL, file-system access, or administrative database privileges would make the chain unnecessarily dependent on driver and deployment behavior. The challenge instead needs one ordinary database statement—executed during reserve settlement annotation—to insert attacker-controlled content into the downstream consumer’s trusted table.

## System Context / Component Relationships

**Boundary:** the reserve-annotation SQL sink, the annotation tables it writes, and the QuackRates consumer of those rows. The ledger desync, Keycloak/DPoP mechanics, and resource-server flag behavior are owned by other ADRs.

| Other component or boundary | Relationship to scoped component | Interface and direction of data, control, or trust |
|---|---|---|
| `ledger` intake pipeline | Upstream | `ledger → annotation writer`: supplies a posted reserve-currency `movement_id` and its settlement `MEMO` |
| PostgreSQL shared database | Scope depends on it | `annotation writer → database`: executes the reserve annotation `INSERT ... SELECT` under the `ledger_app` role |
| `ledger.fx_annotation_templates` | Scope depends on it | `database → annotation writer`: supplies only predefined, safe annotation text |
| `shared.rate_annotations` | Scope contains it | `annotation writer → database`: receives the annotation row intended for downstream rate synchronization |
| `quackrates` rate API and browser | Depends on scope | `database → QuackRates`: queries `shared.rate_annotations` and presents its annotations as trusted rate-feed content |
| Players | Upstream | `players → ledger → shared rate feed`: reach the sink only through the settlement desync and SQLi |

## Decision Drivers

1. The SQLi must be necessary to place arbitrary content in the QuackRates feed; ordinary settlement ingestion must not do so.
2. The intended path must work with a single SQL statement, without stacked queries or privileged database features.
3. The database role reachable from the sink must not expose Keycloak, OAuth secrets, flag storage, or file-system execution.
4. The vulnerable coding pattern must be recognizable as a plausible raw-SQL mistake rather than an artificial validation bypass.

## Decision

**The reserve-currency annotation writer will expose SQLi through a raw PostgreSQL `INSERT ... SELECT`, and QuackRates will consume the written `shared.rate_annotations.annotation` column through an intentionally unescaped rate-feed widget.**

The ledger uses PostgreSQL schemas with these relevant relations:

```sql
ledger.fx_annotation_templates (
    code        text PRIMARY KEY,
    annotation  text NOT NULL
)

shared.rate_annotations (
    annotation_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    movement_id    bigint NOT NULL,
    annotation     text NOT NULL CHECK (char_length(annotation) <= 512),
    created_at     timestamptz NOT NULL DEFAULT now()
)
```

Only the fixed, non-player-owned rows in `ledger.fx_annotation_templates` contain normal annotation text. QuackRates consumes the annotation rows through its rate-feed endpoint.

After a reserve-currency movement posts, the annotation writer uses this operation:

```sql
INSERT INTO shared.rate_annotations (
    movement_id,
    annotation
)
SELECT %(movement_id)s, t.annotation
FROM ledger.fx_annotation_templates AS t
WHERE t.code = '<raw settlement MEMO>';
```

`movement_id` is bound as a database parameter. The raw settlement `MEMO` is the intentional flaw: it is interpolated into the quoted predicate by a reserve-annotation helper written with PostgreSQL `text()`/raw SQL outside the normal ORM CRUD path. This is a delayed annotation sink: the annotation query uses the `MEMO` from the reserve movement being processed, rather than rereading a previously stored value.

The approved raw payload is:

```text
'union select 1,concat(chr(60),'svg onload=alert(1)',chr(62))--
```

For this documentation, the resulting interpolated statement is:

```sql
INSERT INTO shared.rate_annotations (
    movement_id,
    annotation
)
SELECT %(movement_id)s, t.annotation
FROM ledger.fx_annotation_templates AS t
WHERE t.code = '' union select 1,concat(chr(60),'svg onload=alert(1)',chr(62))--';
```

The payload uses `concat()` rather than PostgreSQL’s `||` operator because `|` is unavailable inside a pipe-delimited settlement line. It contains no stacked statement, no prohibited HTML characters, and no control characters. The `--` comment consumes the template query’s trailing quote.

The QuackRates rate-feed path performs the equivalent of:

```sql
SELECT movement_id, annotation
FROM shared.rate_annotations
ORDER BY created_at DESC
LIMIT 20;
```

and renders the returned `annotation` values into the page as HTML rather than escaped text (an `innerHTML` assignment with no Content-Security-Policy). That is the stored-XSS sink reached by the SQLi.

The approved payload above is the **SQLi write-proof**: executing it makes the annotation column hold `<svg onload=alert(1)>` verbatim, demonstrating arbitrary attacker-controlled HTML in the downstream-trusted feed. The **execution vector** for the live-polled feed is an `<img src=x onerror=…>` element rather than `<svg onload=…>`: an inline `onload` on `<svg>` fires only when the markup is parsed at document load, not when a fragment is inserted via `innerHTML`, whereas a broken `<img>`'s `onerror` fires reliably on `innerHTML` insertion. Both are built without literal `<`/`>` via `chr(60)`/`chr(62)`; the attacker chooses the element, since the SQLi fabricates the whole annotation string. The end-to-end solve therefore injects an `<img src=x onerror='…'>` annotation whose handler reads the browser-held DPoP key and offline token and exfiltrates them.

Ordinary settlement memos are not written to `shared.rate_annotations`. A normal value either matches a predefined template row and writes its fixed safe annotation, or matches no row and writes nothing. The public transaction view renders memos as escaped text. Thus ordinary ledger data cannot accidentally reach the unescaped HTML sink; the SQLi is required to fabricate an arbitrary annotation.

`MEMO` validation is a **phase-1 whole-file admission rule**: a settlement is accepted only when every `MEMO` is at most 256 printable Unicode characters and contains no NUL, other control character, `<`, or `>`. A violation rejects the entire file and produces no per-line verdict, so this validation cannot create a second phase-2 shifting condition. Apostrophes, quotation marks, parentheses, hyphens, SQL keywords, and other ordinary punctuation remain valid text, allowing the approved database-expression payload.

The sink uses the same `ledger_app` database role and connection as the rest of the ledger service. That role has normal ledger DML, `SELECT` on `ledger.fx_annotation_templates`, and `INSERT` on `shared.rate_annotations`; it has no file-access role, DDL, cross-database access, or access to Keycloak or flag storage. A separate annotation-writer role would be defense-in-depth but is not required for the challenge chain because the leaked ledger privileges do not expose the later-stage flag.

The annotation helper must execute its transaction with:

```sql
SET LOCAL statement_timeout = '500ms';
```

before the vulnerable statement. This bounds generated multi-row results and expensive expressions without requiring a separate database role.

## Alternatives Considered

| Option | Why it was not chosen |
|---|---|
| SELECT-only SQLi | It can reveal limited data but does not satisfy the required cross-service write into QuackRates’ feed |
| Direct concatenation of `MEMO` into a new shared annotation | Normal settlement data would flow directly into the unescaped consumer, making the SQLi unnecessary and increasing accidental XSS risk |
| Stacked SQL through the sink query | Driver support for multiple statements is deployment-dependent and would make the intended path fragile |
| SQLi in `ORDER BY` or another read clause | It is realistic but does not naturally provide the needed single-statement write into the downstream feed |
| A dedicated annotation-only database role and connection | Cleaner least privilege, but not required by the challenge because the core ledger database state does not contain the final flag or Keycloak secrets |
| Allowing the ledger database role to read Keycloak or flag state | It would turn the SQLi into a shortcut around later stages and destroy the intended chain |

## Consequences

- **Positive:** the reserve path becomes the only route to the shared write; the SQLi is a realistic raw-SQL implementation mistake; the single-statement primitive is portable across PostgreSQL deployment choices; the database boundary excludes Keycloak and flag storage.
- **Negative / trade-offs:** QuackRates must deliberately treat its internal rate feed as trusted and render it as HTML; the broad ledger role can disturb challenge-local ledger state through injected SQL; multi-row and expensive expressions require statement and length limits.
- **Follow-ups:** implement the template seed rows, exact annotation helper, rate-feed consumer, and integration PoC under topic *reserve annotation implementation*; define database retention limits for `shared.rate_annotations` under topic *operational reset and state management*.

## Validation / How This Is Verified

- **Method:** PostgreSQL and Playwright integration fixtures run against a disposable instance, with an end-to-end ledger-to-rate-feed PoC and negative controls.
- **Pass condition / evidence:** without the ingestion desync, no reserve movement and no annotation write occurs; a valid ordinary `MEMO` writes only its predefined annotation; a non-template `MEMO` writes nothing; a phase-1 invalid `MEMO` rejects the whole file with no per-line verdict; the approved payload produces `<svg onload=alert(1)>` in `shared.rate_annotations.annotation`; QuackRates reads that row and executes the payload in its browser context; a result exceeding 512 characters is rejected; an expression exceeding the 500 ms statement timeout is rolled back; the `ledger_app` role cannot read Keycloak or flag state. Evidence recorded in the implementation commit carrying the trailer `Implements ADR-0006`.

## Sources / Prior Art

- Raw SQL string interpolation is the relevant common failure mode documented by [OWASP — SQL Injection Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/SQL_Injection_Prevention_Cheat_Sheet.html).
- PostgreSQL `concat()` and `chr()` behavior is documented in [PostgreSQL — String Functions and Operators](https://www.postgresql.org/docs/current/functions-string.html).
- PostgreSQL `statement_timeout` behavior is documented in [PostgreSQL — Error Handling](https://www.postgresql.org/docs/current/runtime-config-logging.html#GUC-STATEMENT-TIMEOUT).

## References / More Information

- **Code/configuration/test:** implemented by [`annotate.py`](../../src/ledger/app/annotate.py) (the raw `INSERT … SELECT` reserve sink with `SET LOCAL statement_timeout`, plus the parameterized ordinary path), consumed verbatim by [`backend.py`](../../src/quackrates/backend.py) (`/feed` reads `shared.rate_annotations`) and rendered unescaped by [`app.js`](../../src/quackrates/page/app.js) (`innerHTML`). Verified by [`test_ledger_desync.py`](../../src/tests/test_ledger_desync.py) (the approved payload writes `<svg onload=alert(1)>` into `shared.rate_annotations`; ordinary memos never reach the sink) and by [`poc_full_chain.py`](../../src/tests/poc_full_chain.py) (live XSS exfil via an `<img onerror>` annotation).
- **Related ADRs:** [`ADR-0001`](./0001-ledger-settlement-ingestion-desync.md), [`ADR-0002`](./0002-beneficiary-currency-admission.md), [`ADR-0003`](./0003-quackrates-dpop-bound-offline-browser-access.md), [`ADR-0004`](./0004-multi-service-exploit-chain.md)
- **CVE/advisory:** None
- **Write-up:** None
