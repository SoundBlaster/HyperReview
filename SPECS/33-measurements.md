# Attach measurements to a reviewed projection

## HR-MEASURE-001 · Scope

A `hyperreview.measurement.v1` record preserves the producer profile, input
SHA-256, private provenance, display values and review identity. That identity
includes repository, PR, base, merge base, head, request, result and final
preview digests. The same rendered text on another revision needs a fresh
binding. The adapters consume data only. The projection, model input, claims,
tracking event, gate and original comment plan stay immutable.

The view keeps the Hypercode diff first. An optional collapsed section answers
a narrow question for each producer. There is no overall score or change to
merge eligibility. Unavailable fields stay absent.

## HR-MEASURE-002 · Static comparisons

Use the six-member PR artifact from [SpecificationMetrics][metrics] counting
rule v12. Verify its GitHub SHA-256 before parsing any member. Cap the archive
at 4 MiB and each snapshot at 8 MiB. Never extract the archive. Treat both TOML
files as opaque. Require one project and comparison contract, source digests
matching the diff and exact base, merge base and head. This producer compares
branch tips, so a diverged base makes the pair ineligible.

Report project deltas for specification definitions (S) and remaining
opportunities (U). Include CC, cognitive complexity, SLOC and clone pairs
only with corresponding comparable summaries, consistent tool versions and
checked arithmetic. Preserve the provisional status. A larger U can reflect
additional code in scope. No sign implies a quality verdict.

The Python complexity adapter can additionally show up to five changed
functions. Require a verified repository-relative path on both sides, unique
reported name, matching definition line, values in both snapshots and exact
coverage by reviewed excerpts pointing to one shared projection identity.
A shared excerpt, moved file or missing declaration leaves only the supported
facts. A repeated role requires its exact selector in the compiled preview.
Never invent one from a private identity. The address is a navigation aid. A function value describes that
declaration, never the complexity of the entire architecture node.

## HR-MEASURE-003 · Single-build experiments

[SpecLink M8](32-experiment-evidence.md) reports an outcome on a single build.
Decode an unbound export only for local diagnosis. An operator-controlled
receipt pins the exact report bytes and review digest, build correspondence,
resolver, control and settings, unique resolved path, inputs, units, output,
direct holdout, policy, run link and reviewed criterion. The separate attachment
pins receipt bytes, declaration revision, review identity, architecture ID and
source ID. The mapping and semantic correspondence are operator attestations.
Check all three M5 inputs as regular Git blobs on the exact head and verify
the source excerpt before display. Never execute the PR or evaluate its rules.

## HR-MEASURE-004 · Separate component and consumer results

Keep two questions visible in one collapsed block. What changed at the
component? What reached the user? For example, a simulation can find more
items while producing the same number of fully correct results.

| Boundary | Control → variant | Specification at revision `cccccccccccc` |
| --- | --- | --- |
| Local · `CorrectItems` | 61/80 → 74/80 | `DEMO-0044#/acceptance/0` |
| Consumer · `CompleteResults` | 2/5 → 2/5 | `DEMO-0048#/acceptance/0` |

These are synthetic counts. A simulation measures the final output on its
own inputs. User actions, time saved and corrections each need direct evidence.
Equal totals can hide changes to individual cases.

### Resolve the criterion

For a scoped display, include an independently reviewed `mapping` object in
the [private grant](34-measurement-delivery.md). Use the [SpecLink v2 pointer
list](https://github.com/0al-spec/SpecLink/blob/7ce0e4d24e087d3f2fce7f9616701b56c6643995/Experiments/ArchitectureBinding/Proof/M5/mapping.json)
for the measured product. One list covers one passport, one plan and one
declaration revision. It can reference many nodes. A SpecLink host test
belongs to the host's list.

1. The operator checks each declaration's Git bytes, acceptance text and
   FeaturePassport binding before authorizing the list. Pin the config bytes
   separately from the receipt and report. HyperReview does not load YAML,
   infer semantic equivalence or fetch the specification repository.
2. [CriterionBinding](../hyperreview/criterion_binding.py) requires
   `schema_version=2`, a full lowercase Git SHA, `passport_digest` and
   `plan_digest` with the `sha256:` prefix and 1–128 `pointers`. Each row has
   exactly `criterion`, `node_id` and `pointer`. A repeated obligation or
   repeated (revision, node, pointer) invalidates the list. Match the receipt's
   passport and plan digests and the entire criterion. The same pointer can
   occur on two different nodes. Moving an obligation requires a new grant.
3. Freeze the full declaration revision with every address. Show its first
   12 characters next to the node and pointer. The source link refers to
   the application head, which may differ from the declaration revision.
   Keep private paths, case IDs, passport digests and review notes out of
   the comment.

### Select one behavioral source

**SpecLink M8.** Use `single_build_goals.v2` for a mapped local criterion.
The receipt fields `obligation`, `spec`, `pointer` and `declaration_revision`
identify that criterion. The two pooled goals belong to it. The consumer
row records the missing observation even if both goals passed.

**Paired counts.** Use `HyperReview.paired_counts.v1` for one separate
operator export with one or both boundaries. This is a HyperReview input
contract. It requires an exporter with its own observations. It does not
extend SpecLink M8 or combine unrelated runs. The
[executable example](../tests/test_criterion_outcomes.py) creates a complete
synthetic grant, receipt and report. The operator assigns each public metric
to a distinct obligation and boundary through `metrics`.

```json
{
  "local": {"criterion": "assigned", "metric": "CorrectItems"},
  "consumer": {"criterion": "complete", "metric": "CompleteResults"}
}
```

Use the [single-build receipt](32-experiment-evidence.md#hr-exp-001--one-report-from-an-operator-controlled-channel)
with the paired profile and the same head, build, control, inputs, resolution,
direct holdout and mapping attestations. Replace the M8-specific policy,
target, review digest, factor, units, output and single obligation fields with
the cohort digest and environment. The receipt pins the whole report. One
report shares a single cohort, settings pair and run link across its rows.

| Required report fields | Check |
| --- | --- |
| `kind`, `trust`, `admission`, `comparable` | Exactly `paired_counts`, `provider_reported`, `not_evaluated`, `true` |
| `head_sha`, `declaration_revision`, `metric_version`, `environment` | Equal to the pinned receipt. Environment is `synthetic`, `lab` or `field`. |
| `build`, `run_link`, `context`, `settings`, `cohort`, `passport`, `plan` | Equal to the receipt's 64 lowercase hex digits for each digest |
| `rows` | One or two objects. Each contains only `scope`, `metric`, `criterion`, `node_id`, `pointer`, `baseline`, `variant`, `denominator`. |

Use distinct metric labels and at most one row per granted scope. A single
positive denominator applies to both counts within that row. Each count must
be an integer from zero through that denominator. All three fit signed 64-bit
integers. A missing boundary stays explicitly unavailable. A malformed or
unbound row invalidates the optional experiment. The static comparison can
still stand alone. No verdict, improvement claim or cross-build delta follows
from these counts.

## Private replay

Run from an installed HyperReview environment. Use absolute owner-private
input files and an output root outside the saved preview. Obtain the expected
digests from retained publication, Actions and experiment records.

```sh
python -m hyperreview.measurement_replay metrics \
  --bundle "$SNAPSHOT" --preview-sha256 "$PREVIEW_SHA256" \
  --input "$ARCHIVE" --sha256 "$ARCHIVE_SHA256" --output-root "$PRIVATE_OUTPUT"
python -m hyperreview.measurement_replay speclink \
  --input "$REPORT" --sha256 "$REPORT_SHA256" --review-digest "$REVIEW_DIGEST" \
  --output-root "$PRIVATE_OUTPUT"
```

The first command saves a private record and Markdown suffix. The second
saves an unattributed diagnostic, including a fixed reason for a withheld
outcome. Neither command contacts GitHub, publishes or runs inference.

### Development replays

| PR | Reviewed pair | Project Δ S / U / CC / Cog / SLOC | One matched function, CC and Cog |
| --- | --- | --- | --- |
| [SpecGraph #972](https://github.com/0al-spec/SpecGraph/pull/972) | `697d59a…a3ec2dc` | 0 / +8 / +15 / +19 / +37 | [validate_linkage_semantics](https://github.com/0al-spec/SpecGraph/blob/a3ec2dc13f8ddce743abf68820c16e9d3aefeb2e/tools/supervisor.py#L8862) 10 → 18 and 11 → 25 |
| [SpecGraph #973](https://github.com/0al-spec/SpecGraph/pull/973) | `13db85f…94cf7fa` | +6 / +20 / +31 / +29 / +196 | [_run_graph_health_observation](https://github.com/0al-spec/SpecGraph/blob/94cf7fac28a32fa3a84603a5334eccbfcddcb086/tools/supervisor.py#L55652) 7 → 11 and 4 → 11 |

Both comparisons were provisional. Clone pair counts were unchanged.
The collector runs were [51926884733](https://github.com/0al-spec/SpecGraph/actions/runs/51926884733)
and [51962068634](https://github.com/0al-spec/SpecGraph/actions/runs/51962068634).
The test suite uses synthetic fixtures and needs no access to retained PR data.

[metrics]: https://github.com/SoundBlaster/SpecificationMetrics/tree/df46bf944826b9468d2e00a5a0c10700f3387315
