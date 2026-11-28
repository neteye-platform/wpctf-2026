# ADR-0001: Ledger settlement ingestion as a two-phase, unauthenticated intake service

- **Status:** Accepted
- **Date:** 2026-09-11
- **Deciders:** Challenge owner
- **Component:** `ledger` — settlement ingestion subsystem
- **Impact:** Local

## TL;DR

> In the context of the challenge's anonymous entry point, we considered a JSON journal-entry endpoint and a runbook/plan runner. Because the validate-the-whole-file-before-applying-any-line loop needs a justification no reviewer would question, and the list of work must be domain data rather than an HTTP meta-API, we chose a settlement-file intake service (`POST /v1/settlements`) whose prepare-and-apply pipeline carries the intended verdict/posting index desync. Accepted downside: solvers must reason about positional pairing and a custom file format, which lengthens the solve and obliges us to document that format in-app.

## Context

The challenge's first step is a validation/execution desync: the check that gets performed is
not the check that applies to the operation that gets executed (check ≠ use). It is a
multi-service challenge in which this defect is a prerequisite for a vulnerability in another
service.

Fixed constraints for the first step:

- The application must legitimately accept a **list of things to do**, reachable without
  authentication, where each item carries a check worth bypassing.
- The words `batch`, `requests`, `steps` and `actions` are banned from the surface: a list of
  sub-requests names the defect outright.
- The list must therefore be **domain data**, and the two-phase loop must be a business
  requirement rather than an implementation accident.

Double-entry bookkeeping satisfies both: each settlement line is a balanced double-entry movement
in its own right — its debit and its credit offset each other — so the line, not the file, is the
unit of balance, and settlement files carry trailer control totals that must be verified over the
raw lines before any line posts. Whole-file validation is therefore an admission gate, not a claim
that the file applies as one all-or-nothing journal. Non-goal of this
decision: the ledger yields no code execution and holds no flag; the foothold it produces is
consumed by a downstream service.

## System Context / Component Relationships

**Boundary:** the ledger's intake subsystem — `POST /v1/settlements`, its integrity /
prepare-and-check / apply pipeline, and the `GET /v1/settlements/:id` status projection. The
ledger's reporting and currency-conversion endpoints, the downstream services, and the
deployment topology are outside this decision.

| Other component or boundary | Relationship to scoped component | Interface and direction of data, control, or trust |
|---|---|---|
| Teams / customers | Upstream | `teams → ledger`: each team has one ledger account and one account currency; unauthenticated `POST /v1/settlements`, `multipart/form-data`, one settlement file; the originator account identifier is asserted in the file, not authenticated |
| Ledger persistent store (accounts, postings) | Scope depends on it | `ledger → store`: postings written per applied line; account existence and currency resolved in phase 1; debit authorization is `DEBIT == ORIGINATOR` |
| Settlement status reader | Depends on scope | `ledger → teams`: `GET /v1/settlements/:id` renders per-line verdicts taken from the verdict array, therefore **not** ground truth |
| Authenticated ledger reporting (statement / balance views) | Depends on scope | `store → reporting`: balances and derived views; not required to observe postings |
| Public transaction record | Depends on scope | `store → anyone`: per-account movement history readable without credentials — the ground truth against which the status projection is wrong |
| Downstream internal services | Depends on scope | `ledger → downstream`: the reserve-annotation foothold is decided by [`ADR-0006`](./0006-reserve-annotation-sqli-and-rate-feed-xss-sink.md) and the cross-service chain by [`ADR-0004`](./0004-multi-service-exploit-chain.md) |

## Decision Drivers

1. The two-phase loop must be unarguably correct by domain rules, so it never reads as the thing to audit.
2. The check that gets bypassed must have legible stakes — per-line debit authorization, i.e. money.
3. Anonymous reachability must be a documented trust model, not an oversight.
4. The work list must be domain data; no HTTP meta-API vocabulary.
5. Difficulty should come from observability asymmetry (verdicts vs. effects), not from obscurity.

## Decision

**We will implement the challenge entry point as a `ledger` service whose anonymous intake surface is a settlement-file endpoint, `POST /v1/settlements`, processed by a three-phase pipeline that intentionally desynchronizes its verdict array from its posting array.**

- **File format.** `H|` header record (`ORIGINATOR`, `CURRENCY`, `DATE`), one or more `L|` line
  records (`DEBIT`, `CREDIT`, `AMT`, `CUR`, `MEMO`), `T|` trailer (`RECORDS`, `TOTAL`). Each line's
  `CUR` is the **destination** currency of that movement — the currency the submitting originator
  instructs in — and must equal the header's `CURRENCY`. A counterparty's own currency is never
  written on the file; it is known only from the account record.
- **Identity model.** Each customer or team instance has exactly one ledger account. `ORIGINATOR`
  is that account identifier. The account's currency is selected at sign-up from the offered
  currencies, is immutable, and is never the reserve currency of the bank account. The bank is an
  operator-owned account that may be named as a counterparty but is not eligible to be used as an
  originator.
- **Application unit.** Each `L|` line is one independently balanced double-entry movement. A
  settlement file is **not** required to apply as a single all-or-nothing journal: phase 1's control
  totals gate admission of the file as a whole, and once admitted, individual lines that fail
  phase-2 preparation are skipped on their own while the remaining lines still apply.
- **Trust model.** `ORIGINATOR` is asserted, not authenticated — the ACH model, where the
  network trusts the originating institution's declaration. Per-line authorization invariant: a
  line may **debit only the originator account itself** (`DEBIT == ORIGINATOR`); crediting any
  account is permitted to any submitter, subject to the beneficiary currency admission in
  [`ADR-0002`](./0002-beneficiary-currency-admission.md).
- **Phase 1 — integrity and admission.** Structural record parse; originator admission — `ORIGINATOR`
  must resolve to an eligible customer account rather than the operator-owned bank account; currency
  admission — the declared currency must match the originator account's currency, and no line may
  deviate from it; account resolution — **every** account named anywhere in the file must exist,
  including accounts the submitter cannot operate with; and control totals verified against the
  **raw** line records, so a line that later fails preparation still counts toward `RECORDS` and
  `TOTAL`. Any failure here rejects the whole file with no side effect and processes no line — this
  admission step is the only point in the pipeline where the file behaves all-or-nothing.
- **Phase 2 — prepare and check.** A single loop builds `pending` and `checks`. Exactly one failure
  shape is per-line: the account a line **credits** holds a currency other than that line's `CUR`.
  It appends a verdict to `checks` and skips appending to `pending`. Authorization and limit failures
  occur after preparation and append to **both** arrays, so they cannot shift the pairing.
- **Phase 3 — apply.** Iterate `pending`, skipping any index whose `checks[i]` is an error.
- **The intended defect.** Because preparation failures enter `checks` only and never `pending`,
  each unpreparable line offsets the two arrays by one additional slot. From the first unpreparable
  line onward, every later posting is applied under the verdict of an earlier line — shifted back by
  the number of unpreparable lines seen so far — and one posting is dropped per unpreparable line.
  With a single unpreparable line the offset is one and each later posting runs under its immediate
  predecessor's verdict, which is the arrangement the exploit uses.
- **Sole malformed shape.** A line crediting an account whose currency differs from the line's `CUR`
  is the only input that fails per-line preparation, and each such line shifts the pairing by exactly one, so the
  exploit is positional arithmetic. Nothing else can shift it: an unresolvable account reference, a
  currency differs from the originator account's currency, a line deviating from the header currency, and an amount that fails
  numeric parsing are all phase 1 refusals of the entire file. The desync therefore cannot be found by
  fuzzing values — it costs reconnaissance of at least one foreign-currency account.
- **Observability asymmetry.** `GET /v1/settlements/:id` reports per-line outcomes rendered from
  `checks`, keyed by file line number; the applied movements are visible in the publicly readable
  transaction record of the accounts involved.

## Alternatives Considered

| Option | Why it was not chosen |
|---|---|
| JSON `POST /v1/journals` with a `legs` array (closest status quo) | Still presents as a generic array-of-operations, and has no file-level integrity pre-phase to justify validating everything up front |
| JSON sub-request list (`/v1/batch`, `requests: [...]`) | Explicitly ruled out — a generic API batch endpoint telegraphs the defect |
| Runbook / workflow runner accepting a plan of steps | Best fit for later gadgets, but its "custom action" step hands the solver an obvious code-execution hop this step must not provide |
| Notification-campaign or payment-ops list | No domain rule forces validating the whole file before applying any line, and no per-item check with meaningful stakes |
| Second malformed shape (`AMT=1.500,00`) | Unparsable amounts fail phase 1, so the file is rejected before the desync is reachable; also makes shift parity non-deterministic |
| Unresolvable account reference as a second per-line shaper | A submitted identifier that does not exist is the first thing anyone fuzzes; making it shift the pairing hands the desync away for free and leaves the currency reconnaissance optional. Made a whole-file refusal instead, which usefully doubles as a probe for which account identifiers exist |
| Dropping the per-line `CUR` column once the header declares a currency | Considered and refused: the destination currency is domain data the instruction must carry per movement, and a redundant column costs nothing |
| Fail-open on an absent verdict (`checks[i]` missing ⇒ approved) | Unreachable: `len(checks) ≥ len(pending)` always, so no out-of-range read exists; recording a dead defect |
| Control totals verified over prepared postings only | Would reject every file containing an unpreparable line, eliminating the desync |

## Consequences

- **Positive:** the loop has a review-proof justification; the bypassed check protects money; the anonymous surface is an explicit trust model; having exactly one malformed shape makes the intended exploit deterministic, testable, and impossible to stumble into by accident; verdict-vs-effect asymmetry yields difficulty without hidden magic.
- **Negative / trade-offs:** solvers must reverse-engineer a file format and positional pairing, lengthening the solve — so the format must be documented in the shipped application; reaching the one malformed shape depends on being able to tell from public records that some account holds a different currency, and on that account existing as a resolvable reference, so both are correctness requirements rather than conveniences; the ledger needs accounts and a parser although it never reaches code execution; an asserted originator must be justified in the application's own documentation or it reads as sloppiness rather than as a trust model.
- **Follow-ups:** publish the settlement file format as in-application documentation (challenge owner, topic: player-facing docs); playtest time-to-first-desync and tune line ordering if it exceeds the target solve time (challenge owner, topic: difficulty calibration). The downstream foothold is recorded in [`ADR-0006`](./0006-reserve-annotation-sqli-and-rate-feed-xss-sink.md).

## Validation / How This Is Verified

- **Method:** integration exploit PoC executed against a disposable ledger fixture in the challenge test harness, alongside a negative control. Live health checks are non-mutating and do not submit settlements or consume challenge state.
- **Pass condition / evidence:** a file denominated in the originator account's sign-up currency whose line 1 credits an account holding a different currency, line 2 debits the originator account, and line 3 debits any account other than the originator account results in line 3 posted and line 2 absent from the ledger, while `GET /v1/settlements/:id` reports line 3 as rejected and the posted movement appears in the affected accounts' transaction records. The negative control — the same line 3 submitted with no unpreparable line ahead of it — is rejected by the `DEBIT == ORIGINATOR` authorization check and leaves every non-originator balance unchanged. A file naming an account that does not exist is refused outright and processes no line, as is a file whose declared currency differs from the originator account's currency or in which a line's `CUR` deviates from it; neither refusal produces a per-line verdict. Evidence recorded in the implementation commit carrying the trailer `Implements ADR-0001`.

## Sources / Prior Art

- CWE-696 — Incorrect Behaviour Order, classification of this defect class: [MITRE — CWE-696](https://cwe.mitre.org/data/definitions/696.html)
- Nacha — ACH file structure: fixed-width records in which every header record is closed by a
  control record carrying entry counts, debit/credit sums and a hash total, and in which a "balanced"
  file carries its own offset (settlement) account. The real-world origin of validate-the-whole-file-
  then-apply and of trailer control totals:
  [Nacha — ACH Files (developer guide)](https://achdevguide.nacha.org/ach-file-overview)

## References / More Information

- **Code/configuration/test:** implemented by [`parser.py`](../../src/ledger/app/parser.py) (raw-record parsing, MEMO/amount well-formedness), [`pipeline.py`](../../src/ledger/app/pipeline.py) (the three-phase prepare/apply desync), [`currency.py`](../../src/ledger/app/currency.py), [`annotate.py`](../../src/ledger/app/annotate.py), [`models.py`](../../src/ledger/app/models.py), [`main.py`](../../src/ledger/app/main.py). Verified by [`test_ledger_desync.py`](../../src/tests/test_ledger_desync.py) (desync: the payload line posts while its projected verdict is `AUTH_REJECTED` and the approved filler is dropped; binary phase-3 `APPROVED` rule; sole beneficiary-currency shifter) and end-to-end by [`poc_full_chain.py`](../../src/tests/poc_full_chain.py).
- **Related ADRs:** [`ADR-0002`](./0002-beneficiary-currency-admission.md) — restricts the “crediting any account” freedom stated above to same-currency beneficiaries, as an admission rule that this record's desync cannot defeat. [`ADR-0006`](./0006-reserve-annotation-sqli-and-rate-feed-xss-sink.md) — specifies the reserve-annotation SQLi and downstream shared-table effect. [`ADR-0004`](./0004-multi-service-exploit-chain.md) — places this defect in the end-to-end chain.
- **CVE/advisory:** None
- **Write-up:** None
