# ADR-0002: Beneficiary currency admission and the unobtainable reserve currency

- **Status:** Accepted
- **Date:** 2026-09-11
- **Deciders:** Challenge owner
- **Component:** `ledger` — currency admission and the reserve account
- **Impact:** Local

## TL;DR

> In the context of making the reserve-currency conversion path reachable only through the ingestion authorization bypass, we considered a reserve-specific guard on the bank account and a symmetric currency constraint on both sides of a line. Because ledger intake and currency-admission policy must contain nothing that looks reserve-aware — conversion and annotation routing may be reserve-specific under `ADR-0006` — we chose a general admission rule — a line may credit only an account holding its own declared currency — enforced ahead of the desync, paired with a reserve currency no customer can obtain, accepting that customers never get a legitimate cross-currency payment.

## Context

`ADR-0001` specifies unauthenticated settlement intake: a file denominated in the destination
currency of the submitting originator account, whose lines may debit only that account itself and
may credit other accounts, processed by a prepare-then-apply pipeline whose verdict and posting
arrays desynchronize on lines that fail preparation.

Value moving between accounts of differing currencies is converted automatically, and the reserve
annotation sink specified by [`ADR-0006`](./0006-reserve-annotation-sqli-and-rate-feed-xss-sink.md)
is specific to converting the bank account's **reserve** currency. Since a line declares only the
destination currency and never a counterparty's currency, the reachability question is not "can a
customer cause a conversion" but "can a customer name the bank account on a line". Under `ADR-0001`
alone a customer could credit the bank directly — a line denominated in the customer's own currency
paying a reserve-currency beneficiary crosses the boundary and fires the conversion path with no
bypass at all.

## System Context / Component Relationships

**Boundary:** the currency rules applied to intake lines and the conditions under which an account may hold a currency. Outside: the sink's SQL query and shared-table effect owned by `ADR-0006`, the downstream service implementation, and the deployment topology.

| Other component or boundary | Relationship to scoped component | Interface and direction of data, control, or trust |
|---|---|---|
| Customer accounts (attacking teams) | Upstream | `teams → ledger`: each team has exactly one account, and sign-up selects its single currency from the offered list; settlement files as in `ADR-0001` |
| Ledger persistent store (accounts) | Scope depends on it | `ledger → store`: reads each named account's currency during line preparation |
| Bank (reserve) account | Depends on scope | `store → bank`: operator-owned, the only account holding the reserve currency, which is on no offered list and cannot be used as an originator |
| Reserve conversion path | Depends on scope | `ledger → reserve annotator`: taken only when a posted movement crosses into or out of the reserve currency; its SQLi write effect is decided by [`ADR-0006`](./0006-reserve-annotation-sqli-and-rate-feed-xss-sink.md) |
| Ordinary conversion path | Sibling in scope | `ledger → ordinary annotator`: taken for any other cross-currency movement and annotates it correctly |
| Public transaction record | Depends on scope | `store → anyone`: per-account movement history readable without credentials, for the bank as for a customer account |

## Decision Drivers

1. Crossing into or out of the reserve currency must be impossible without the `ADR-0001` authorization bypass.
2. Nothing in ledger intake or currency-admission policy may look reserve-aware; the restriction must read as ordinary settlement policy that happens to protect the interesting account. Conversion and annotation routing are outside this driver and may be reserve-specific under `ADR-0006`.
3. Movement across a currency boundary must remain possible at all, or the conversion code is unreachable dead code.
4. One customer, one account, and one currency per account, chosen at sign-up and immutable.

## Decision

**We will enforce currency compatibility as a beneficiary-side admission rule and make the reserve currency impossible for a customer account to obtain.**

- **Admission.** A line is preparable only if the account it **credits** holds that line's declared
  destination currency. This is an admission failure, not an authorization check: it appends a verdict
  without appending a posting, so the line never enters the posting array and cannot be executed by a
  shifted verdict. Per `ADR-0001` it is also the **only** shape that fails per-line preparation, hence
  the only thing that shifts the pairing — in practice the sacrificial line of an attack credits the
  bank.
- **Directional by design.** No currency constraint applies to the account named on the **debit**
  side. Symmetric admission would make it impossible for any movement to cross a currency boundary,
  and conversion would never run.
- **Unobtainable reserve currency.** The reserve currency is absent from sign-up and from every other
  surface a customer can reach; no customer account can ever hold it. It exists solely on the
  operator-owned bank account, which is nevertheless a **real, resolvable account**: it appears in
  phase 1 acceptance like any other reference, is not eligible to be used as an originator, and is
  refused by the per-line rules when named as a beneficiary. That
  existence is load-bearing — an unresolvable reference would reject the whole file, so the attack's
  sacrificial line and its victim line both require the bank to be nameable.
- **Consequence.** Taking from the bank requires naming it on the debit side, where the only remaining
  gate is `ADR-0001`'s `DEBIT == ORIGINATOR` check — which the desync defeats and nothing else gives a
  customer. The reserve currency itself appears in no field a customer writes.
- The SQLi, query, write target, and downstream QuackRates consumer are decided by
  [`ADR-0006`](./0006-reserve-annotation-sqli-and-rate-feed-xss-sink.md). This record only makes
  the reserve path reachable solely through the `ADR-0001` desync.

## Alternatives Considered

| Option | Why it was not chosen |
|---|---|
| Status quo — `ADR-0001`'s "may credit any account" | Crediting the bank is a free route into the reserve conversion path, so the first vulnerability stops being a prerequisite |
| Symmetric admission — constrain the debit side too | No movement could ever cross a currency boundary; the conversion sink becomes unreachable dead code |
| Enforce the rule as an authorization check so the desync can defeat it | Paying into the bank would then be reachable by the same shift as the theft, so the sink would no longer require taking anything; the rule must be non-defeatable |
| A reserve-specific guard ("bank accounts are not admissible counterparties") | Would put reserve-aware code in ledger intake and admission policy, advertising the target and giving the sink's location away |
| Require a separate FX credential for cross-currency movement | A credential the ledger has no other use for, and a signal that crossing a currency boundary is the interesting move |
| Allow a second currency on an account, or change it after sign-up | Breaks the one-customer-one-account-one-currency model `ADR-0001` depends on and makes historical movements ambiguous |

## Consequences

- **Positive:** ledger intake and currency-admission policy hold no reserve-aware branch — one general, explainable settlement rule reproduces the whole closure (conversion and annotation routing may still branch on the reserve currency under `ADR-0006`); necessity rests on exactly two rules, so there are only two places to accidentally break it; the blocking rule doubles as the exploit's shifter, so the defense and the vulnerability share one mechanism instead of being bolted together.
- **Negative / trade-offs:** there is no low-stakes route to the sink — reaching it means actually taking from the bank; customers never see a legitimate cross-currency payment, and the ordinary annotator is observable only on a theft from a peer in another currency; the admission rule rejects a payment a real customer would expect to succeed; the offered currency set must stay large enough that the rule reads as policy rather than as a puzzle piece.
- **Follow-ups:** the per-team isolated instance model is recorded as a fixed given in [`ADR-0004`](./0004-multi-service-exploit-chain.md), with only its reset and operational details open under topic *instance topology* (challenge owner); publish the offered currencies, destination-currency semantics and rejection reasons under topic *player-facing docs* (challenge owner).

## Validation / How This Is Verified

- **Method:** ledger unit and integration tests, plus the `ADR-0001` desync PoC, run against disposable fixtures in the challenge test harness. Live health checks are non-mutating and do not exercise settlement rules.
- **Pass condition / evidence:** signing up in the reserve currency is not offered and is rejected; a file naming the bank account is accepted by phase 1 — the reference resolves — while its line is refused at admission, and placed as the last line behind a shifting line is still **not** posted, so the rule is not desync-defeatable; a shifted line crediting the bank never posts in any arrangement; only a shifted line debiting the bank produces a reserve-currency movement and its annotation, while a shifted line debiting a peer in another currency produces the correctly annotated ordinary conversion. Evidence recorded in the implementation commit carrying the trailer `Implements ADR-0002`.

## Sources / Prior Art

- Correspondent banking, in which an institution settles in a currency it does not itself issue and only through a designated account: [Wikipedia — Correspondent banking](https://en.wikipedia.org/wiki/Correspondent_banking)
- Classification of the gate this record protects (per-line authorization): [MITRE — CWE-863 Incorrect Authorization](https://cwe.mitre.org/data/definitions/863.html)

## References / More Information

- **Code/configuration/test:** implemented by [`currency.py`](../../src/ledger/app/currency.py) (beneficiary-side admission), [`pipeline.py`](../../src/ledger/app/pipeline.py) (admission wired into phase 1/2 with no reserve-awareness outside phase-3 routing in [`annotate.py`](../../src/ledger/app/annotate.py)), and the seed [`20-seed.sql`](../../src/db/20-seed.sql) (offered currencies; reserve `XDR` held only by the non-originator `BANK-RESERVE`). Verified by [`test_ledger_desync.py`](../../src/tests/test_ledger_desync.py) (a bank credit never posts in any submission arrangement; only a desync'd bank *debit* yields a reserve movement) and [`poc_full_chain.py`](../../src/tests/poc_full_chain.py).
- **Related ADRs:** [`ADR-0001`](./0001-ledger-settlement-ingestion-desync.md) — provides the destination-currency semantics, the `DEBIT == ORIGINATOR` check this record leaves as the sole defeatable gate, the whole-file refusal of unresolvable account references that makes the bank's existence a requirement, and the prepare/apply desync this record's failure mode drives. [`ADR-0006`](./0006-reserve-annotation-sqli-and-rate-feed-xss-sink.md) — specifies the sink reached only when this record permits reserve conversion.
- **CVE/advisory:** None
