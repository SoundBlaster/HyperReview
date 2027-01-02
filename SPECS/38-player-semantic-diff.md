# Player.resume() · Could a wrong start pass after a wording edit?

## HR-HISTORY-008 · Compare two readings of one recording

Run `semantic-diff` on a single local PlayerResume experiment. The
[Hypercode IR diff](11-compiled-preview.md) examines structure. [Outcome
comparison](37-outcome-revisions.md) pairs independent executions across
revisions. This command keeps every recorded verdict and evaluates the
readings on the same attempt. The original First/Any summary still
isolates which presentation counts.

Two interpretations were chosen by hand for
`player.resume.preserves-position` in `fp.speclink.player.resume`.

* [0052, /acceptance/0, First](https://github.com/0al-spec/SpecLink/blob/3279a9a0637d50f0dbb1f3e3d24fe4b4ce3cfba8/.specgraph-workspace/specs/nodes/SPECLINK-SPEC-0052.yaml#L22-L26)
  requires the first frame.
* [Proposal 0016, Any](https://github.com/0al-spec/SpecLink/blob/6c2383fdba7277ef3c7869a21d39a7b104a2d6a8/.specgraph-workspace/docs/proposals/0016-semantic-diff.md)
  hypothetically accepts any match from resume entry through synchronous
  return, within that same operation.

Both require the requested video and a position within ±500 ms inclusive.
A known position in the current session for this video, including zero,
takes precedence over the saved API position. Fix this target before
examining the decision, play argument or presentation.

## HR-HISTORY-009 · Supply one private run

Use the original v2 bytes and the corresponding scenarios v1 and catalog
from [the SpecLink exporter](https://github.com/0al-spec/SpecLink/tree/e281abf095be269f2b0422352b3f9cb550127e62/Experiments/OutcomeHistory).
Retain the producer's history and scenarios SHA-256 independently.
Use absolute owner-private paths. Pass the execution commit in `REV`.

```sh
python -B -m hyperreview.measurement_replay semantic-diff \
  --repository 0al-spec/SpecLink --revision "$REV" \
  --input "$PRIVATE/history.json" --sha256 "$HISTORY_SHA256" \
  --scenarios "$PRIVATE/scenarios.json" --scenarios-sha256 "$SCENARIOS_SHA256" \
  --catalog "$PRIVATE/catalog.json" --journal-root "$PLAYER_ARCHIVE" \
  --output-root "$PRIVATE/results"
```

The existing readers check the export and reconstruct every scenario link.
This profile additionally pins the reviewed node, passport, policy,
producer and mapping sources. It checks scenario addresses, case sets,
criteria, titles and ordered steps independently of Swift names and row
order. A stale or ambiguous binding aborts the report.

HyperReview accepts two reviewed sets of source digests for scenarios v1.
Both use the same PlayerResume scenario map. The original explicit
bindings pair with the original contracts. The compact profile and
passport digest selections pair with the `forwarded` command contracts from
[SpecLink #82](https://github.com/0al-spec/SpecLink/pull/82).
Mixed pairs, renamed paths and unknown digests abort the report even if
the catalog and sidecar agree. The report records the accepted set in
`declaration.catalog_inputs`.

While retained, use the same trusted format 2 archive as the producer.
The reader opens `plan.json`, `outcomes.json` and attempt JSON under the four
activation directories. The evidence SHA-256 binds the ordered comparisons
to the activation and installed artifact. The reader joins each attempt
to its conditions, exact journal bytes and operation. It checks markers, slots,
media and presentation order, then compares First with the recorded
answer. The supplier owns archive replay and build checks. HyperReview
runs offline without invoking retained binaries or following catalog
paths. A supplied archive must match throughout.

Omit `--journal-root` after the archive expires. The provider's recorded
First match already satisfies Any. A history alone lacks later frames,
so a violation leaves Any and Any exact unknown. A failed First also fails
exact First at the same target. An exact match on that first frame would
fall within the original ±500 ms. This inference leaves the failure cause
open. The play argument cannot supply media identity or the saved API input.

## HR-HISTORY-010 · Read the witness

The private bundle contains `semantic-diff.json` and `semantic-diff.md`.
The search includes controls and unlinked attempts. Count each attempt
once across all scenario references. No case name selects a verdict.

| Record at target 42 s | First | Any | Interpretation |
|---|---|---|---|
| First 0 s, later 42 s | violated | met | Observed counterexample |
| First lost, later 42 s | unknown | met | Positive witness only |
| First 0 s, no later evidence | violated | unknown | Coverage unconfirmed |
| Confirmed disabled | unavailable | unavailable | Outside the enabled window |

Only complete coverage can justify a negative Any. The pilot supplies
ordered samples without such a guarantee. Synthetic tests separately
exercise complete windows. Finding no counterexample leaves equivalence
open. A matching first frame witnesses Any by definition.

Read `decision_ms`, `received_ms` and `frames` separately. A correct argument
can still precede a wrong start. Keep the stronger checks at
`/acceptance/1` in review, including the regression scenario. Ask the
owner whether a delayed correction should count. This is a local
`provider_reported` comparison with `bdd_verdict=not_evaluated` and
`admission=not_evaluated`. Implementation changes, user perception and
the effect on the entire specification require independent evidence.

## HR-HISTORY-011 · Review a clause at its original address

[0057](https://github.com/0al-spec/SpecLink/blob/4ffe6841ffa9d938ad9f2e2f0db928aad9808e14/.specgraph-workspace/specs/nodes/SPECLINK-SPEC-0057.yaml)
defines this review. The adopted obligation remains in 0052. The
`review` section pairs its wording with proposal 0016 and the
[M11 controls](https://github.com/0al-spec/SpecLink/blob/2f0414695dfa76add9e14027ddd7fc0ea6c82c58/.specgraph-workspace/docs/proposals/0017-swiftproof-roadmap.md#L65-L97).
Alternative readings remain hypotheses pending owner confirmation.
Both inherit the same passport, criterion, pointer and existing scenarios.
An ambiguous address or substituted or reordered step aborts comparison.
The JSON retains ordered step digests alongside the stable IDs.

| Column | Edit relative to the adopted First reading |
|---|---|
| `selector` | Accept any matching presentation in this operation |
| `tolerance` | Require an exact position on First to isolate the tolerance edit |
| `combined` | Require any exact match |
| `position` | Give saved API time priority, keeping First and its ±500 ms band |

An observation of 41.5 s at target 42 s satisfies First at the inclusive
limit. Rejecting Any exact additionally needs a complete window. Only
explicitly closed synthetic controls assert completeness. Controls stay
outside the observation count. Each original attempt keeps the first-frame
finding and its links including the stricter regression check.

To link local author evidence, pass `--intent-sources FILE` and
`--intent-sha256 PIN` through an independent channel. The trusted
SpecLink `Experiments/ResumePriority/intent.py` reader can display exact
wording locally with `--show-words`. HyperReview accepts the digest-only
projection of five ordered revisions. It rejects extra fields and foreign
addresses. Omission leaves local attribution unavailable. Intent and
permission to change the requirement remain open in both modes.

## HR-HISTORY-012 · Separate two position sources

Search all authorized attempts before requesting work. For
`review.priority_example.state=already_distinguished`, read the observed
differences in `review.relations.position`. The original matrix already
includes a known zero. `review.retained_position_search.inputs` separates
equal known and saved positions from missing inputs. An export alone
lacks these independently recorded inputs.

For a **local probe** over a narrower authorized inventory, add
`--position-attempt "$ATTEMPT_SHA256"` once per enabled attempt. Copy full
values from `attempts[].attempt` of the verified run. Choose the inventory
before interpreting the new observation. Each supplied digest must match
one active attempt in this exact recording. Export-only mode, repeated
IDs, prefixes, disabled attempts and foreign IDs fail closed.

This selection affects only the search for a missing priority probe.
The original table, counts, observed differences and complete recording
stay visible. For example a retained recovery with both inputs at 42 s
cannot distinguish the priority. In the same recording a known zero
can already distinguish it. Report the local gap together with that
full-recording difference. The local gap supplies no equivalence claim.

* `review.retained_position_search` lists all original attempts.
* `review.position_scope.retained` lists selected IDs in recording order,
  their count, agreement, differences and unresolved facts.
* `review.position_scope.with_targeted` adds the same separate Swift
  reading to that search when supplied. Pass the same selection on replay.

When a witness is missing, inspect `resume-priority.swift` in the private
bundle. Its state is `unexecuted`. Review the exact bytes, both expectations
and the companion runner in a trusted SpecLink checkout. Record the source
SHA-256 before execution. The runner checks its own fixed source and observes
the first presentation. Use fresh absolute private paths outside the repo.

```sh
python3 -B Experiments/ResumePriority/m11.py run \
  --example "$BUNDLE/resume-priority.swift" \
  --reviewed-example-sha256 "$REVIEWED_EXAMPLE_SHA256" \
  --output "$PROBE" --scratch-path "$SCRATCH" --cache-path "$CACHE"
```

Keep the result digest from the trusted run. Repeat the original
`semantic-diff` invocation with the same export, pins and optional
archive, adding all three arguments.

```sh
  --witness "$PROBE/witness.json" --witness-sha256 "$WITNESS_SHA256" \
  --reviewed-example-sha256 "$REVIEWED_EXAMPLE_SHA256"
```

HyperReview requires the operator's two independent pins. The reader
consumes values only. It never dispatches the example or follows commands
in data. The original `attempts` remain intact. One separate Swift
observation appears in `review.targeted` and in the comparison table.
Its operation and artifact identify its own scope. Given known zero for
this video and session and a saved 42 s, both expectations precede the
observation. Replaying identical inputs reconstructs that same single
row and adds no execution. Independent revision comparisons continue
through `outcome-diff`, including the original node and reuse checks.
The targeted observation keeps its own source revision and artifact.
The operator checks the separate runner plan and measured sources.
A valid frame of another video in this operation is a recorded failure
of the requested video condition. A foreign operation cannot supply a frame.

`attempt_count` counts original rows, including disabled cases. The input
type remains in `observations`. Under `review`, `retained_attempts` counts
the original rows and `attempt_count` includes the optional additional
row. `enabled_attempts` and `unavailable_attempts` partition this total.
Within enabled attempts, `observed_first_frames` counts known First findings
and `unknown_first_frames` counts the remaining gaps. A later presentation
cannot fill a missing First. The export-only mode uses provider findings.
