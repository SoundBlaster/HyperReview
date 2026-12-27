# Add a late measurement to one published review

An optional local process can add [measurements](33-measurements.md) after
the review is published. The normal publisher, review thread and model never
wait for it. There is no new workflow schedule, score, merge condition or
model request. The original publisher needs no config change.

## HR-LATE-001 · Operator grant

Create a separate owner-private config and state directory outside all worker
roots. Use absolute paths, directories mode 0700 and files mode 0600. A single
config covers one repository already allowed by the active publication
config. Pin the SHA-256 of the exact config bytes. The new journal binds the
entire measurement config. Use fresh state for any changed authorization.

This example is a template for a **dry run**. Replace the paths, publisher
digest and Unix timestamp. Use the time of activation to exclude older reviews.
For a retained replay, use a lower bound within the last 24 hours.

```json
{
  "schema": "hyperreview.measurement-worker.v1",
  "repository": "0al-spec/SpecGraph",
  "mode": "dry_run",
  "published_since": 1798276400,
  "publication_config": "/absolute/private/publisher/config.json",
  "publication_config_sha256": "<64 lowercase hex digits>",
  "state_root": "/absolute/private/measurement-dry-run",
  "profiles": [{
    "profile": "SpecificationMetrics.v12",
    "display": "project_and_functions.v1",
    "branch": "main",
    "workflow": ".github/workflows/specificationmetrics-pr-comment.yml",
    "analyzer_sha": "df46bf944826b9468d2e00a5a0c10700f3387315",
    "contract_digest": "1dceaca4b2236e5ebe2ce359805b1b4b22de3a7f754bc2a84b7560f277815d7b"
  }]
}
```

```sh
python -m hyperreview.measurement_worker --config "$GRANT" --pr 973
python -m hyperreview.measurement_worker --config "$GRANT" \
  --launchd-plan "$OUTPUT" --python "$INSTALLED_PYTHON"
```

Review the saved `plans/<id>/comment.md` and `plan.json`. The first command
requires dry-run mode when selecting a PR. The second only writes a plist.
It pins the config digest and wakes the local process once a minute. The
label is `com.hyperreview.measurements`. Installation is an explicit operator
action. Use `update_existing` only after approving disclosure and selecting
a fresh state root. Stop the agent and revoke its grant to disable future
ticks. A timer can also invoke the module with just `--config`.

## HR-LATE-002 · Data channels

The static profile authorizes the fixed project and function fields in
[the adapter](../hyperreview/specification_metrics.py). The worker checks
the latest 100 Actions artifacts for one unexpired exact PR and head name.
It verifies a successful same-repository `workflow_run`, branch, path,
run identity, attempt, workflow revision, GitHub artifact digest, producer
revision and comparison contract. A PR job, a log and a Markdown summary
cannot authorize display. The binary reader has a 4 MiB limit.

Use at most one experiment profile alongside the static profile. Set
`review` to the exact private
`Review` record, `source_id` and `architecture_id` to the reviewed mapping,
`declaration_revision` to its verified revision, `receipt` and `report` to
private paths and `receipt_sha256` to the independently approved digest.
Only one receipt and one report are read. The [receipt fields](32-experiment-evidence.md)
and [synthetic example](../tests/test_measurements.py) specify the input.
The worker reads only the named head blobs for the map, sheet and implementation.
It never follows references in the aggregate. A result is provider-reported.
The reviewer or exporter must attest to the criterion, settings, scope and
build correspondence before granting disclosure.

For `SpecLink.criterion_evaluation.v1`, use `display=single_build_goals.v2`
with a reviewed [mapping](33-measurements.md#hr-measure-004--separate-component-and-consumer-results).
This explicitly authorizes a short declaration revision with the node and
pointer. Legacy `single_build_goals.v1` grants retain their original display
fields. To show paired component and consumer counts, select
`HyperReview.paired_counts.v1` with `display=scoped_counts.v1`, `mapping`
and `metrics` instead. Both new displays use renderer 2. Existing plans retain
renderer 1 and replay byte for byte. Changing the profile requires a new
config digest and journal.

## HR-LATE-003 · One bounded update

Read the primary journal in read-only mode. Select the newest published
delivery per PR in the last 24 hours after the configured cutoff. Check one
job per tick. Retry discovery at most every five minutes. When both profiles
apply, allow ten minutes after publication for the pair, then accept the
available evidence. The first frozen addition ends discovery for that job.
A later second report needs explicit review.

Verify the saved manifest, primary plan, confirmed tracking event, preview,
original comment and publication receipt. Recheck the live PR, account,
revision tuple, gate reference and unique owned marker. Insert the complete
collapsed block between preview and CI. Omit an addition exceeding the
65,536-byte total. Neither the original publication nor the gate changes on
failure.

A `hyperreview.measured-publication-plan.v1` freezes the grant digest,
original digests, rendering version, observation records and target comment
ID. The [broker](../hyperreview/publication.py) checks the exact plan and
comment digests, removes the gate, CI and measurement in reverse order and
verifies the original comment and preview. It shares the primary PR lock
and keeps a separate receipt. Only PATCH is possible. A changed ID, manual
edit, duplicate marker or moved head observed before writing stops the update.
GitHub comment writes have a race window between the last read and PATCH.
The broker verifies the resulting body and rechecks revisions afterwards.

Retry an uncertain write with the exact same plan after five minutes, up to
three attempts. A confirmed matching body avoids a second PATCH. Keep unresolved
plans for operator reconciliation. Terminal and orphan plan files expire
after seven days. The journal retains at most 2048 jobs. Originals and model
artifacts keep their existing retention.
