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
