# Player.resume() · Could a wrong start pass after a wording edit?

## HR-HISTORY-008 · Compare two readings of one recording

Run `semantic-diff` on a single local PlayerResume experiment. The
[Hypercode IR diff](11-compiled-preview.md) examines structure. [Outcome
comparison](37-outcome-revisions.md) pairs independent executions across
revisions. This command keeps every recorded verdict and varies only
which presentation counts. The experiment runs once.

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
so a violation leaves Any unknown. Recompute neither media identity nor
source from the play argument.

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
