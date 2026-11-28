# Architecture Decision Records

Every settled challenge-design or infrastructure decision has one record in
[`adr/`](adr/). Discussions and undecided proposals are not recorded here.
Copy [`adr-template.md`](adr-template.md) only after the named deciders have
approved the decision.

## Status Legend

- **Accepted** — approved and currently authoritative. Every ADR starts here.

Rejected choices are recorded under **Alternatives Considered** in the accepted
ADR, not as separate proposed or rejected records.

## Index

| ADR | Decision | Status | Date | Component / impact | Relations |
|---|---|---|---|---|---|
| [`ADR-0001`](./adr/0001-ledger-settlement-ingestion-desync.md) | Ledger settlement ingestion as a two-phase, unauthenticated intake service | Accepted | 2026-09-11 | `ledger` component / Local | Entry point of the chain; feeds the currency-conversion sink and downstream service trust; constrained by [`ADR-0002`](./adr/0002-beneficiary-currency-admission.md) |
| [`ADR-0002`](./adr/0002-beneficiary-currency-admission.md) | Beneficiary currency admission and the unobtainable reserve currency | Accepted | 2026-09-11 | `ledger` currency rules / Local | Sole non-defeatable gate in front of reserve-currency conversion; forces the `ADR-0001` desync as the only route to the sink |
| [`ADR-0003`](./adr/0003-quackrates-dpop-bound-offline-browser-access.md) | DPoP-bound offline access for the QuackRates browser client | Accepted | 2026-09-11 | `quackrates`, Keycloak, rate resource server / Cross-component | Consumes the shared-database foothold; makes the browser-held DPoP key the secret required to reach the protected flag image |
| [`ADR-0004`](./adr/0004-multi-service-exploit-chain.md) | Multi-service exploit chain from ledger foothold to protected JPG flag | Accepted | 2026-09-28 | Challenge architecture / Challenge-wide | Orchestrates `ADR-0001` through `ADR-0003` and fixes the cross-service data and trust boundaries |
| [`ADR-0005`](./adr/0005-caddy-two-origin-reverse-proxy.md) | Caddy reverse proxy with separate application and flag origins | Accepted | 2026-09-28 | Deployment networking / Challenge-wide | Publishes the `ADR-0004` origin separation and preserves the public URL needed for DPoP validation |
| [`ADR-0006`](./adr/0006-reserve-annotation-sqli-and-rate-feed-xss-sink.md) | Reserve-currency annotation SQLi and shared rate-feed XSS sink | Accepted | 2026-09-28 | `ledger` annotation writer and shared rate feed / Cross-component | Converts the reserve-currency foothold into a QuackRates-consumed row and supplies the stored-XSS sink |

Add one row per existing ADR. Do not reserve rows or numbers for future work.

Each ADR's implementation and verification evidence is linked in its own
**References / More Information** section; the code lives under
[`../src/`](../src/), and implementation commits carry the `Implements ADR-NNNN`
trailer.

## Process

1. **Decide first.** Keep drafts and discussion outside `docs/adr/`; create the
   record as **Accepted** only after the named deciders agree.
2. **Allocate permanently.** Use the next available four-digit number and
   `docs/adr/NNNN-kebab-title.md`; never reuse or renumber an ADR.
3. **Record one decision.** Keep the completed ADR to approximately one rendered
   page and separate unrelated decisions.
4. **Complete the audit trail.** Record actual alternatives, component
   relationships, accepted trade-offs, and a concrete validation method. Commit
   no TBDs or unresolved choices.
5. **Update decisions in place.** Correct an accepted ADR directly when the
   decision changes. Git history preserves the previous wording, so do not
   create superseding ADRs merely to retire a superseded statement.
6. **Link precisely.** Use relative links and backticked ADR IDs; cite specific
   path:line anchors, commit SHAs, PRs, CVEs, or canonical advisories. Describe
   future work by topic rather than inventing an ADR number.
7. **Preserve traceability.** Update this index with the ADR and link its
   implementation and verification evidence. Implementation commits should use
   the trailer `Implements ADR-NNNN`.
