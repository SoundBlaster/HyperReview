# HyperReview specifications

These documents define the proposed MVP contract. Requirements using MUST,
MUST NOT, and SHOULD describe intended implementation obligations; they do not
assert that enforcement already exists. Changes to these obligations need a
reviewable specification diff.

| Document | Requirement namespace | Responsibility |
|---|---|---|
| [Product](01-product.md) | HR-PROD | Scope and useful reviewer output |
| [Architecture](02-architecture.md) | HR-ARCH | Composition, ownership, provider boundary |
| [Contracts](03-contracts.md) | HR-DATA | Evidence, identities, job lifecycle, publication |
| [Security](04-security.md) | HR-SEC | Trust, eligibility, isolation, credentials |
| [Verification](05-verification.md) | HR-VERIFY | Acceptance scenarios and evaluation |
| [MLflow](06-mlflow.md) | HR-TRACK | Experiments, spans, assessments, and data minimization |
| [Evidently](07-evidently.md) | HR-EVAL | Comparable cases, quality reports, regression semantics |

[The intake milestone](08-intake-milestone.md) records the implemented subset
and its boundaries; it does not relax the full MVP requirements.

[The model contract](09-model-contract.md) defines the provider-neutral request
and proposed-result boundary for the next P1 increment.

[Local HTTP inference](10-local-inference.md) defines the loopback provider
boundary and its readiness/receipt limits.

[Paired compilation](11-compiled-preview.md) defines the external compiler,
identity/provenance checks, and local Markdown explanation boundary.

[Local tracking](12-local-tracking.md) defines metadata-only MLflow delivery,
retrospective workflow traces, and the bounded recovery outbox.

[Controlled pilot boundaries](13-pilot-boundaries.md) defines synthetic cases,
numeric local Evidently reports, and local own-PR feedback capture.

[Evaluation handoff](14-evaluation-handoff.md) defines the local sanitized report
export and its recovery limits.

[Structured composition](15-structured-composition.md) defines one model-authored
node plan and deterministic rendering of Hypercode and identity references.

The `.hc` model names architecture responsibilities with explicit IDs.
[SPECS/02-architecture.md](02-architecture.md) maps those IDs to requirements.
Markdown specifications supply behavioral semantics; `.hcs` supplies values and
property contracts. Neither node names nor property values enforce runtime
behavior by themselves.

Manual intake uses Python 3.10+ with its standard library, pinned SpecificationCore and `gh`; the exact
pilot model is Codex Luna 6 with reasoning `low`; unattended isolation remains
an operational obligation. These documents
are plain Markdown specifications, not a SpecPM package or registered SpecGraph
nodes. Future tooling integration must preserve their IDs and status.

- [Local preview feedback](16-preview-feedback.md): revision-bound `ok`/`not_ok` records, with optional local notes.

- [Publication dry-run](17-publication-dry-run.md): local comment plans with live eligibility and revision checks; no GitHub writes.

- [Codex generation](18-codex-generation.md): the selected manual pilot, restricted CLI invocation and standard validated artifacts.

- [19 — SpecificationCore and project quality](19-specification-quality.md).

- [Change-focused projections](21-change-focused-projections.md): profile v2
  granularity guidance and the pinned SessionMonitor #117 extraction example.

- [Local worker intake](22-worker-intake.md): serialized discovery, pinned request
  handoff, bounded retries/retention and a reviewable launchd plan; no inference
  or publication authority.

- [Private worker previews](23-worker-private-preview.md): explicit pinned Codex
  isolation, one bounded job, terminal replay protection and private compiled output.

- [Automatic publication](24-automatic-publication.md): repository-scoped standing
  grants, metadata tracking, immutable private snapshots and comment delivery recovery.

- [Automatic review gates](25-automatic-review-gates.md): explicit thread grants,
  analysis-start notices, owned-thread completion and fail-closed recovery.

- [Stack-independent review](26-stack-independent-review.md): common architecture
  understanding, existing Hypercode and documentation evidence, bounded generic
  selection and optional language helpers; intended contract and staged plan.

- [Bounded architecture context](27-bounded-architecture-context.md): reviewed
  declarative families, unchanged Hypercode/reference context, selected relationship views
  and concise source-grounded public explanations.

- [Controlled reviewer evaluation](28-controlled-reviewer-evaluation.md): sealed
  real-PR comparisons and native MLflow/Evidently observations.

- [Review-derived model corpus](29-review-corpus.md): frozen feedback and inputs,
  separate model/validator cases and comparable model-only experiments.

- [Local d1 shadow triage](30-d1-shadow.md): independent, private observations
  alongside already completed previews, without review or publication authority.

- [Declared relation facts](31-declarative-facts.md): offline, field-granted
  JSON extraction with source pointers; not connected to intake or publication.

- [Review measurements](33-measurements.md) binds static comparisons to
  saved reviews. [SpecLink experiments](32-experiment-evidence.md) use a
  separate single-build profile and [aggregate schema](contracts/speclink-m8.schema.json).
  [Late delivery](34-measurement-delivery.md) can update one confirmed comment
  under a separate operator grant.

- [Symbol correspondence](35-symbol-correspondence.md) compares two pinned
  compiler graphs locally, with optional criterion-level address selections.

- [Outcome history](36-outcome-history.md) compares builds in one local
  experiment and follows criterion addresses across pinned revisions.

- [Outcomes across revisions](37-outcome-revisions.md) compares two local
  experiments at matching activations and reports when the inputs differ
  too much to compare.

- [Player.resume() semantic diff](38-player-semantic-diff.md) compares two
  readings of one criterion across all attempts in a single recording.
