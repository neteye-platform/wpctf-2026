<!--
Create an ADR only after the decision has been approved. Discussion, drafts,
live proposals, unresolved choices, and TBDs must not enter docs/adr/.

- Save records as docs/adr/NNNN-kebab-title.md, using the next available
  four-digit number. Never reuse or renumber an ADR.
- The initial status is Accepted. Correct approved ADRs in place when the
  decision changes; Git history preserves the previous wording.
- Keep one decision per ADR and target approximately one rendered page.
- Link existing ADRs relatively with backticked IDs, for example
  [`ADR-0003`](./0003-kebab-title.md). Never cite an unallocated ADR number.
- Prefer precise source anchors: path:line, commit SHA, PR number, CVE, or a
  canonical advisory URL.
- Replace all placeholders and remove italic guidance before committing.
-->

# ADR-NNNN: [Short decision title]

- **Status:** Accepted
- **Date:** YYYY-MM-DD
- **Deciders:** [Names or roles]
- **Component:** [Primary software or infrastructure component]
- **Impact:** [Local | Cross-component | Challenge-wide]

## TL;DR

*In two or three lines, identify the scope, choice, main reason, and accepted downside. The Y-statement below is optional and may be replaced with ordinary prose.*

> In the context of **[use and scope]**, we considered **[option A]** and **[option B]**. Because **[principal drivers]**, we chose **[option]** to achieve **[desired quality]**, accepting **[main downside]**.

## Context

*Describe the existing state, the problem being solved, and fixed constraints or non-goals. Include only settled facts; do not include unresolved questions or an implementation runbook.*

[Context]

## System Context / Component Relationships

*Define the component boundary and its relevant relationships to the rest of the challenge. Include upstream and downstream components, dependencies, interfaces, and data/control/trust flows. Consider the application, exploit surface, container/Podman deployment, checker, entrypoint, and flag pieces where applicable. Write “None” rather than silently omitting a relationship.*

**Boundary:** [What is inside and outside this decision]

| Other component or boundary | Relationship to scoped component | Interface and direction of data, control, or trust |
|---|---|---|
| [Caller or input source] | Upstream | `[source] → [scope]`: [interface/data/trust] |
| [Dependency or host] | Scope depends on it | `[scope] → [dependency]`: [interface/control/trust] |
| [Consumer or dependant] | Depends on scope | `[scope] → [consumer]`: [interface/data/trust] |

## Decision Drivers

*List the few drivers that determined the outcome, in priority order.*

1. [Security, challenge-design, operational, or maintainability driver]
2. [Driver]
3. [Driver]

## Decision

**We will [state the chosen action, policy, or component boundary].**

*Add only the details needed to make the decision unambiguous, such as required invariants, interfaces, or scope exclusions. Keep implementation instructions elsewhere.*

[Essential decision details]

## Alternatives Considered

*Mandatory. Include the status quo and only options that were actually evaluated. Record the final reason each was not chosen; do not preserve live proposals here.*

| Option | Why it was not chosen |
|---|---|
| [Status quo or alternative] | [Failed driver or unacceptable trade-off] |
| [Alternative] | [Failed driver or unacceptable trade-off] |

## Consequences

- **Positive:** [Benefits and qualities gained]
- **Negative / trade-offs:** [Costs, limitations, and explicitly accepted risks]
- **Follow-ups:** [Agreed work only, with an owner or reference; otherwise “None”. Name future work by topic, never by an unallocated ADR number.]

## Validation / How This Is Verified

*Name concrete evidence that will confirm the decision: an exploit proof, automated test, health check, container assertion, configuration check, or named manual checklist.*

- **Method:** [Verification mechanism and where it runs]
- **Pass condition / evidence:** [Observable result and relative link, if available]

## Sources / Prior Art

*List material that directly informed the decision, using the most specific stable anchor available. If no source was warranted, write exactly `None — trivial/reversible`.*

- [Source, specific anchor, and relevance]

## References / More Information

*List implementation traceability and further reading. Use relative links for repository content. Link related ADRs with backticked IDs. For external material, identify its type and use the canonical publisher URL.*

- **Code/configuration/test:** [Relative link plus path:line, commit SHA, or PR number]
- **Related ADRs:** [Existing linked ADR IDs, or “None”]
- **CVE/advisory:** [CVE identifier or Publisher — advisory title](canonical HTTPS URL)
- **Write-up:** [Publisher or author — title](canonical HTTPS URL)
