# Show a SpecLink experiment alongside an architecture review

A reviewer should be able to answer two questions at a
glance. Which component did the experiment vary? Where did the team measure
the outcome? A change at one component can disappear by the next boundary.

The [measurement adapters](33-measurements.md) support private replay. The [Hypercode map](../architecture/reviewer.hc)
places `ExperimentBinding` under validation and `ExperimentSummary` under
presentation. Both leave the generated architecture and review gate alone.

## What the reviewer sees

Here is a **local mock-up** using the [public SpecLink fixture][fixture].
The selector identifies where the setting changed. The criterion identifies
where the producer measured the result.

<details>
<summary>SpecLink · one build · PlaneGate ×1.25 → ColorPlateaus</summary>

**Local criterion** · met. The variant lost 1 of 2 previously covered ends
and removed 1 of 2 labelled background points. Both limits allow equality.

`DepthRegion > PlaneGate` · `DEMO-SPEC-0001#/acceptance/0` · rev `222222222222`

**User outcome** · no separate observation in this report.

`provider_reported` · admission `not_evaluated`

</details>

The gate recovered an end in this fixture. At the final output the variant
gained one end and lost another. Equal counts hide that exchange. These
details come from the [M7 comparison][host]. **The M8 aggregate omits the
baseline removal rate and gained ends.** It cannot establish an improvement,
a change between commits, grid correctness or fewer manual corrections.

## HR-EXP-001 · One report from an operator-controlled channel

A separate, operator-controlled process runs [SpecLink][host]. M5 resolves an
authored Hypercode address. M6 records observations. M7 checks baseline,
repeat and variant on a single instrumented build. M8 evaluates one mapped
criterion at one output. Only SpecLink computes these results.

For two observed boundaries, a separate [paired count profile](33-measurements.md#hr-measure-004--separate-component-and-consumer-results)
accepts an operator export instead of the M8 verdict. The M8 wire format stays
unchanged. Neither a local `met` nor an output name supplies a user outcome.

HyperReview MUST accept at most one explicitly selected M8 export per preview,
outside the PR checkout and the immutable preview bundle. Read its bounded
bytes once from a private regular file. Never run PR code, fetch referenced
files, scan a report directory, wait for a benchmark or expose this channel to
the model. An authored [JSON relation](31-declarative-facts.md) and a green
[CI check](17-publication-dry-run.md#optional-ci-evidence) cannot supply it.

The **private binding record** joins two independently managed inputs.
An operator-approved exporter retains an evaluation receipt separately from
the report. HyperReview adds a PR attachment after the compact preview is
final. The exporter never needs access to the PR or its credentials.

```text
SpecLink evaluation receipt ──┐
                              ├─ ExperimentBinding → ExperimentSummary
HyperReview PR attachment   ──┘
```

| Group | Required facts and source |
| --- | --- |
| Export | Producer profile and revision, exact report SHA-256 and expected `reviewDigest` from an independently retained evaluation receipt |
| Address | M5 map, sheet and implementation paths and content digests, resolver version, context, selector and unique resolved element path |
| Experiment | Build and source identity, target, policy and run-link identities, operation, output, metric version, observation origin, split, mode and settings |
| Criterion | Passport and plan identities, declaration revision, spec ID, obligation and exact `/acceptance/N` from the reviewed target |
| PR attachment | Repository, PR, base, merge base, head, preview digest, head-side source reference, reviewed projection address and permitted display fields |

The exporter supplies the first four groups. The trusted planner looks up
one permitted receipt by repository, head and reviewed address in a local
operator index. The index must bind the selected receipt digest independently
of the report. Limit the lookup to one local read of a receipt up to 16 KiB
under an owner-private root. Reject symlinks and non-regular files for both
inputs. Zero or multiple matches leave the review unchanged. The planner
pins the attachment to the final compact preview digest **after** any
[tracking refresh](../hyperreview/publication_worker.py). A grant for a
specific profile can automate this lookup without a manual step on every PR.

For a private replay, select a receipt directly and omit the PR attachment.
A local diagnostic with incomplete scope MUST remain unattributed.
Never infer the address, policy or revision from a filename, branch or prose.
[SpecLink's review reference][evaluation] commits to evaluation inputs.
Changing the output alone can leave that reference intact. Verify the exact
report bytes against the independent receipt as well. A receipt establishes
which bytes the operator selected. Execution remains provider-reported.

## HR-EXP-002 · Decode the aggregate

Use the [closed input profile](contracts/speclink-m8.schema.json) for
`SpecLink.criterion_evaluation.v1`. The profile is selected out of band.
Require at most 4096 UTF-8 bytes, at most two levels of objects, unique
keys, integer count tokens and finite numbers. Check each numerator
is at most its denominator after schema validation. Preserve exact counts.
HyperReview checks internal consistency and never applies thresholds itself.

| Input | Interpretation | Display |
| --- | --- | --- |
| `met` | Comparable, both goals met | Both fractions with their units |
| `unmet` | Comparable, at least one missed goal | Both fractions and which limit was missed |
| `withheld` | No decision, no fractions | Fixed reason locally, no PR attachment in v1 |
| Absent, malformed, mismatched or untrusted | No usable report | Omit the block, keep a private reason code |

`missing_policy` can coexist with `comparable=true`. Only
`incompatible_comparison` has `comparable=false` in this profile.
Missing evidence never becomes zero loss. Preserve `provider_reported`
and `admission=not_evaluated` in every displayed result.

Check the [synthetic output](contracts/speclink-m8.example.json) from the
repository root with `check-jsonschema` if available. This checks shape only.

```sh
check-jsonschema --schemafile SPECS/contracts/speclink-m8.schema.json \
  SPECS/contracts/speclink-m8.example.json
```

## HR-EXP-003 · Bind the experiment to a review

A PR attachment MUST pass all four checks.

1. Match the operator's record to the exact [review snapshot](03-contracts.md)
   and preview. The reviewed change spans `merge_base_sha` to `head_sha`.
   A changed `base_sha` also invalidates the binding. Only the head can host
   this single-build experiment. The criterion's declaration revision is a
   separate identity.
2. Require a reviewed build-to-head correspondence and verify each M5 input
   against a regular Git blob at that head using the pinned path and bytes.
   A working copy can include untracked sources even when it records a valid
   commit. Keep such experiments local. No fallback to a file with the same name.
3. Match the resolved authored element to exactly one head-side projection
   node through a reviewed mapping with the same source reference. Two
   selectors can address the same element. Two distinct elements can share
   one declaration. Neither text equality nor a shared line proves identity.
   Keep the measured output distinct from the control and from later consumers.
4. Match the [FeaturePassport obligation][mapping] to one criterion at its own
   revision. A reviewer verifies the pointer and its meaning before the exporter
   can use that mapping. Moving or splitting the criterion requires a new
   mapping. A passing host test for SpecLink and a passing criterion for the
   measured application answer different questions.

A missing map, ambiguous address or unsupported binding leaves the ordinary
review available. No extra `stage_id` is needed. To show a **PR delta** later,
require a producer contract covering both builds, both maps, reviewed address
correspondence and comparable runs. Two M8 verdicts cannot supply this.

## HR-EXP-004 · Render only the reviewed scope

Use a fixed template with reviewed labels from the product's authored map
and a bounded metric vocabulary from the producer profile. The common reviewer
does not dispatch on repository, implementation language or framework.
Keep the Hypercode diff first. Append one collapsed block labelled as a
single-build experiment. Show the control, output, scope, criterion and both
goals. Link only to an already validated head source. Allow only explicitly
approved aggregate fields and labels. Require the direct observations and
holdout scope of the [M8 profile][criterion] for a criterion outcome. Keep
reconstructions and tuning runs separate. Escape Markdown and HTML and reject
links, mentions and control characters in labels. Keep raw pins, producer paths,
case IDs, traces, device data, operator prose and local references private.

An experiment is supporting evidence. It MUST NOT change the claim ledger,
`.hc`, `.hcs`, model request, evaluation scores, MLflow event, gate lifecycle,
eligibility or publication authority. A consumer observation needs its own
measurement and scope. Never derive it from an upstream criterion. For example,
running a crop on every input differs from retrying only failed detections
with that crop. Keep separate denominators and label a retrospective simulation
as such. A missing edit log leaves the number of user corrections unknown.

## HR-EXP-005 · Preserve the publication plan

For [opt-in delivery](34-measurement-delivery.md), require a separate operator disclosure grant
alongside existing publication authority. Scope it to a repository, producer,
criterion, address and allowed fields. Pin its digest in the attachment.
[Planning](../hyperreview/publication.py) keeps the existing budget for
the marker, preview, CI and gate link. Insert the whole experiment block
between preview and CI only if the final comment fits 65536 UTF-8 bytes.
Keep the existing document unchanged on omission. Compare the final body
when choosing create, update or unchanged.

Version the plan when including evidence. Freeze the checked, display-safe
snapshot and rendering version under the plan and comment digests. The broker
reconstructs the suffixes in reverse order, verifies the unchanged preview
digest and applies the [existing recovery checks](24-automatic-publication.md)
and [current revision and delivery rules](03-contracts.md#publication).
A missing optional report before planning is harmless. A modified frozen plan
fails integrity checks. Retries reuse exact bytes. A late report can update the confirmed comment only under a separate
disclosure grant. Legacy plans replay unchanged.

## Delivery and acceptance

| Stage | Check before advancing |
| --- | --- |
| Private replay | Reproduce the [synthetic evaluation][fixture]. Exercise both goal outcomes, a missing policy and an incompatible comparison. Reject an altered count even with an unchanged review reference. |
| Head-bound dry run | Check a positive tracked example, an untracked input, a moved selector, a shared declaration and a stale base. Only the verified mapping gets a block. The ordinary preview stays byte-identical. |
| Optional delivery | Test CI and gate-link combinations, one byte over budget, changed plan bytes, retry after an uncertain write, and a new head. Confirm no extra model request, GitHub comment or merge condition. |

[host]: https://github.com/0al-spec/SpecLink/tree/a9405fd16fca84a934041811b181305f9f0b3c6b/Experiments/ArchitectureBinding
[fixture]: https://github.com/0al-spec/SpecLink/tree/a9405fd16fca84a934041811b181305f9f0b3c6b/Experiments/ArchitectureBinding/Fixtures
[mapping]: https://github.com/0al-spec/SpecLink/blob/a9405fd16fca84a934041811b181305f9f0b3c6b/.specgraph-workspace/specs/nodes/SPECLINK-SPEC-0030.yaml
[criterion]: https://github.com/0al-spec/SpecLink/blob/a9405fd16fca84a934041811b181305f9f0b3c6b/.specgraph-workspace/specs/nodes/SPECLINK-SPEC-0047.yaml
[evaluation]: https://github.com/0al-spec/SpecLink/blob/a9405fd16fca84a934041811b181305f9f0b3c6b/Experiments/ArchitectureBinding/Sources/ArchitectureBinding/Evaluation.swift
