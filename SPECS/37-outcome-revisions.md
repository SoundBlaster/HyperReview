# Compare outcomes across revisions

## HR-HISTORY-004 · Separate a build switch from a PR change

Did the head introduce a failure at the same point in the experiment?
Read down each column for a [single run](36-outcome-history.md). Read
across each row to compare revisions. Consider this illustrative
`Player.resume()` history with a 42 s target.

| Activation | Selected case on both sides | Base | Head | Revision change |
|---|---|---|---|---|
| A | `reference` | `met` at 42 s | `met` at 42 s | `both_met` |
| B disabled | `flag-off` | `unavailable` | `unavailable` | `unavailable` |
| B enabled | `regression` | `violated` at 0 s | `violated` at 0 s | `persistent_violation` |
| A after rollback | `restored` | `met` at 42 s | `met` at 42 s | `both_met` |

Both runs regress on the switch to enabled B and recover on rollback.
The PR introduces no new violation in this example. If B had met the
target on the base, the enabled B row would show `regression`.

## HR-HISTORY-005 · Pin two independent runs

To compare effects, use two owner-private [`speclink.outcome_history.v2` exports](https://github.com/0al-spec/SpecLink/blob/c7a006b67b519296eeb7de1e33fafacd349b7fe6/Experiments/OutcomeHistory/README.md)
from separate runs. The caller supplies the repository, full Git commit
IDs and independent SHA-256 pins over the original bytes. The base is the supplied
commit. The command never substitutes the merge base or current branch.
The operator must check that laboratory and device conditions match.
Neither version attests those conditions. If you have only a v1 export,
recover the original format 2 archive and its independent pins to export v2.
The condition digest cannot identify the selected case.

```sh
python -m hyperreview.measurement_replay outcome-diff \
  --repository OWNER/REPO --base-sha "$BASE_SHA" --head-sha "$HEAD_SHA" \
  --base-input "$PRIVATE/base.json" --head-input "$PRIVATE/head.json" \
  --base-sha256 "$BASE_SHA256" --head-sha256 "$HEAD_SHA256" \
  --output-root "$PRIVATE/results"
```

Apply [the history contract](36-outcome-history.md#hr-history-002--bind-the-input)
to each export under its own pins. The two Git commits must differ and
belong to the same repository. Require the same feature and passport ID.
Reject a reused run, plan, replay, evidence digest, activation, attempt,
operation or journal. These checks cover control attempts too. A rejected
pair produces no report. Matching hashes bind the supplied bytes without
authenticating the producer. Keep `outcomes --previous` for criterion
address changes only.

## HR-HISTORY-006 · Align selected attempts

Require the same specification node, focused criterion and acceptance
pointer. Compare the full criterion ID → pointer map regardless of list
order. Require matching node, passport, policy and condition hashes,
target, unit, roles, build configurations and ordered activation positions.
Source files, executable bytes and test bundles may change between revisions.
Even a documentation edit inside the pinned specification can change its
digest. This version conservatively withholds the comparison in that case.

Write private `outcome-diff.md` and `outcome-diff.json` reports. The
`hyperreview.outcome_diff.v1` result preserves the selected observations,
coverage and provenance for both `base` and `head`. If valid histories
disagree on a comparison requirement, set
`status=not_comparable`, list `reasons` and leave `pairs` empty.

Require the same selected `scenario_id` at each matching position. For
example, PlayerResume's `reference` and `new-session` control share a
condition digest. Moving `selected` from one to the other while keeping
`selected_scenario_id` fixed invalidates the export. If valid histories select
different cases at the same position, include `scenario_id` in `reasons`.
If either or both histories use v1, include `scenario_id_missing`.
Either reason sets `status=not_comparable` and `pairs=[]` for the entire run pair.

For `status=comparable`, pair selected rows by `sequence` and `build` and
record their common `scenario_id`. Keep rollback as its own position.
Include controls in coverage counts and exclude them from the verdict.
Classify each pair in order.

| Base → head | `change` |
|---|---|
| Disabled on both sides | `unavailable` |
| Disabled on exactly one side | `availability_changed` |
| Both enabled, either outcome unknown | `inconclusive` |
| `met` → `violated` | `regression` |
| `violated` → `met` | `recovery` |
| `violated` → `violated` | `persistent_violation` |
| `met` → `met` | `both_met` |

Preserve decision and transfer separately. A player can receive zero and
still show 42 s first. A transfer mismatch remains visible even when the
effect is `met`. Keep `scope=local`, `trust=provider_reported` and
`admission=not_evaluated`. Replay establishes no cause, runs no archived
code and has no worker or publication step.
