# Offline outcome comparison

## HR-HISTORY-001 · Replay a recorded experiment

A [SpecLink history](https://github.com/0al-spec/SpecLink/blob/c7a006b67b519296eeb7de1e33fafacd349b7fe6/Experiments/OutcomeHistory/README.md) describes
one local run. It can contain two different binaries compiled from the same
commit. The following example uses the [Player.resume() experiment](https://github.com/0al-spec/SpecLink/blob/c32199c982ab8b67305d4024d8d7205dab2099ea/.specgraph-workspace/docs/reviews/player-resume-outcome.md).
The same target reached both builds. The first frame differed.

```diff
 PlayerResume
   PositionSelection
   PlaybackDelivery
-  FirstPresentedFrame.Met
+  FirstPresentedFrame.Violated
```

| Measurement | A | B |
|---|---:|---:|
| Expected | 42 s | 42 s |
| Decision | 42 s | 42 s |
| Received by play | 42 s | 42 s |
| First frame | 42 s | 0 s |

The binary switch is the comparison boundary. The first frame after
reactivating A was at 42 s. The expired-token criterion has no observations.
The sketch describes the selected cases. Child order has no execution semantics.

From a trusted checkout with HyperReview's pinned dependency, run

```sh
python -m hyperreview.measurement_replay outcomes \
  --repository 0al-spec/SpecLink --revision "$MEASURED_COMMIT" \
  --input "$PRIVATE/history.json" --sha256 "$EXPORT_SHA256" \
  --output-root "$PRIVATE/results"
```

Use absolute, owner-private paths and obtain the export digest from the
trusted producer. The CLI writes a new directory with `outcomes.md` and
`outcomes.json`. A pair of distinct enabled builds also yields `before.hc`
and `after.hc`. Keep local evidence subject to the producer's retention policy.
This command has no model, GitHub, worker, publication or admission step.

## HR-HISTORY-002 · Bind the input

Accept UTF-8 `speclink.outcome_history.v1` and `speclink.outcome_history.v2`
up to 128 KiB each, including for `--previous`. Require exact keys for the
declared version, unique identities, expected repository and Git commit, and
the digest of the exact bytes. Reject duplicate keys, role collisions,
unexpected prose fields, changed artifact identities and misordered or
missing obligations.
Require the full declared criterion list at every activation, including
entries with zero tests and attempts. Keep build test counts stable across
reactivations. The exporter checks Git and archive contents. HyperReview
checks consistency under the supplied pins and cannot independently establish
the truth or completeness of a producer's inventory.

Version 2 adds two required fields to version 1.

| Field | Source and check |
|---|---|
| `attempt.scenario_id` | Copy `case.name` from the verified plan for every attempt, including controls. Require unique names within each activation and criterion. |
| `activation.selected_scenario_id` | Use the experiment's prescribed case for this activation. The sole selected attempt for the focused criterion must carry that name. |

Both names must match `[a-z][a-z0-9_-]{0,63}` in full. Reject missing,
empty, malformed or duplicate attempt names and inconsistent selections.
The name identifies an experiment case within a criterion. An attempt
ID identifies one execution. A condition digest can cover several cases.
SpecGraph addresses BDD scenarios separately. Only the producer checks
the underlying plan. An operator needs a separately trusted export pin to
detect coordinated changes to the names and selection.

For an optional comparison of addresses, also pass `--previous`,
`--previous-sha256` and `--previous-revision`. Within one repository,
feature and passport ID, follow exact criterion IDs. Preserve both
(revision, node, acceptance pointer) addresses and record added, removed,
moved and retained addresses. A changed node or passport digest stays
visible even when addresses match. Matching an address establishes no
semantic equivalence. Never pool observations from different runs.
For a comparison of the observed effects at two Git revisions, use the
separate [`outcome-diff` command](37-outcome-revisions.md).

## HR-HISTORY-003 · Compare selected effects

1. Each activation selects exactly one attempt for the focused criterion.
   Match the declared condition digest and target. Exclude controls from
   the pair. Keep their outcomes in the private comparison. For v2, retain
   `scenario_id` on both timeline rows and controls.
2. Compare consecutive enabled activations across different artifacts.
   Keep disabled attempts visible as `unavailable`. A missing effect is
   `unknown` and makes a transition inconclusive. Disabled rows never
   receive the reactivation mark (↩). Only an enabled build seen enabled
   earlier can receive it. A return requires a switch back from another
   enabled build. A consecutive repeat of the same build is no switch.
3. Only `met` → `violated` is a regression. The producer evaluates the
   effect. Equal positions can refer to different media, and a consumer can
   recover a correct position despite a changed input. Preserve the
   decision, transfer and effect separately. Never infer causation.
4. Select the most recent regression across the entire history. If there
   are none, select the last transition. Store this pair as
   `highlighted_transition` and use it for the title, table, diff and both
   sketches. With no eligible pair, store null and omit both sketches.
   Keep every regression visible above the fold, even after recovery.
5. Report the latest enabled activation separately, including repeated
   builds and missing effects. `last_enabled` is its zero-based timeline
   index or null. Display activation numbers starting at one. A return
   with a violated effect is a failed return even when the preceding
   build also violated the criterion. In that case there is no additional
   regression. A return with an unknown effect remains inconclusive.
6. Keep `scope=local`, `trust=provider_reported` and
   `admission=not_evaluated`. The profile has no worker grant. The pinned
   compiler validates the two synthetic sketches in CI. Offline replay
   does not execute the archived binaries or repeat a live launch check.

[Tests](../tests/test_outcome_history.py) use a synthetic motion controller
to check this contract independently of the player and its programming language.
