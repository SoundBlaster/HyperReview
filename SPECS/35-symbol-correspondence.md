# Follow a symbol across revisions

## HR-SYMBOL-001 · Exact correspondence

Can a reviewer still find a declaration after a refactor? Compare two
compiler snapshots with the same module, language, generator, platform,
graph format and declared extraction profile. The Swift adapter indexes
`identifier.precise` (a Swift USR) once per graph. A shared key must have
the same kind on both sides. Duplicate or missing IDs invalidate the input.

A name, file, line or architectural role never joins two records. Keep both
locations when a symbol moves. A one-sided ID means it was observed on
one side only. A rename, changed signature, different owner, generated
code or visibility change may explain a difference. Matching IDs alone
cannot establish a call, behavior, test coverage or criterion satisfaction.

This diagnostic is local. It has no path into model input, measurements
published on a PR, a review gate or the worker. Keep the architecture ID,
criterion address and compiler ID separate.

## Replay a pair

Use precomputed, owner-private regular files in one directory. The operator
checks the source snapshots, compiler settings and generated inputs, records
each variant and retains the manifest SHA-256 independently. The graph does
not attest its Git revision. Replay checks the requested full commit IDs
and pinned bytes. It does not fetch a repository, build code or follow URIs.

`pair.json` (8 KiB maximum) takes the following shape. Replace digest
placeholders with 64 lowercase hex characters over the original file bytes.

```json
{
  "schema": "hyperreview.symbol_pair.v1",
  "repository": "owner/project",
  "before": {
    "revision": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "profile": "debug-internal",
    "variant": "regular",
    "graph_sha256": "<before graph SHA-256>"
  },
  "after": {
    "revision": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "profile": "debug-internal",
    "variant": "regular",
    "graph_sha256": "<after graph SHA-256>"
  }
}
```

Place `before.symbols.json` and `after.symbols.json` beside the manifest.
Each is a Swift Symbol Graph with 1–20,000 Swift `s:` IDs and at most 16 MiB.
Use different `variant` labels for an experimental patch over a checkout.
That yields a variant comparison, which must stay separate from the PR diff.

```sh
python -m hyperreview.measurement_replay symbols \
  --input "$PRIVATE/pair.json" --sha256 "$MANIFEST_SHA256" \
  --base-sha "$BASE_SHA" --head-sha "$HEAD_SHA" --output-root "$PRIVATE/results"
```

The command prints a new private directory. `symbols.md` summarizes counts.
`symbols.json` retains the input pins and rows ordered by exact ID. A missing
occurrence is `null`. Symbols without a source location can still match.

## Optional criterion selection

Add `selection_sha256` on **both** sides and supply `before.selection.json`
and `after.selection.json` (up to 256 KiB each). The local address report
used in this experiment has these fields.

| Field | Check |
|---|---|
| `module`, `graphTool`, `graphDigest` | Match graph name, generator and `sha256:` plus the raw graph digest. |
| `criterion.id`, `criterion.text`, `binding` | Match across both selections. |
| `fixtureRevision`, `admission` | Preserve the 40-hex fixture identifier separately from Git. Require `not_evaluated`. |
| `addresses` | 1–256 unique IDs. Each `precise`, `kind`, dot-joined `symbol`, relative `path` suffix and one-based `line` must agree with the graph. Retain operator-supplied `role` and `basis` per side. |

The selection is supplied externally. Plain role labels and rationale remain
operator claims (`role_source=operator_unverified`). Addresses with `element`
or `passportRole` require the independent exports below. Replay historical
selections without exports using `--unverified-selection`. That option discards
all role, element and basis claims (`role_source=discarded`). It cannot be
combined with export pins. In both modes the JSON lists the union of selected
IDs and preserves both graph occurrences even if one selection drops an ID.
Counts for the whole module remain separate. A signature candidate stays a candidate.

## SpecLink bindings

Obtain one [SpecLink export][producer] per **prepared build**. Store the two
owner-private files `before.bindings.json` and `after.bindings.json` beside
the graphs, each at most 128 KiB. Obtain their SHA-256 pins independently
from the trusted export step. Retaining pins in the editable pair alone would
let someone relabel a selection and recompute every checksum.

```sh
python -m hyperreview.measurement_replay symbols \
  --input "$PRIVATE/pair.json" --sha256 "$MANIFEST_SHA256" \
  --base-sha "$BASE_SHA" --head-sha "$HEAD_SHA" \
  --before-bindings-sha256 "$BEFORE_EXPORT_SHA256" \
  --after-bindings-sha256 "$AFTER_EXPORT_SHA256" \
  --output-root "$PRIVATE/results"
```

With just the graphs, pair and exports, the consumer derives the selection
from the exports. With separate selections it requires exact agreement. In
both cases use the original file bytes. A failed check creates no report.

| Question | Required evidence |
|---|---|
| Which declaration is bound? | Each `speclink.symbol_bindings.v1` export identifies the repository, revision, variant, build profile, graph, module, generator, fixture, passport, feature, criterion and binding. Each assignment must match the plan slot, passport role, element, precise ID, kind, name, relative path and one-based line and column. |
| Was the owner entered? | Report the producer's per-operation journal hit separately. A declared method or a graph match cannot supply a hit. |
| Did the value reach the consumer? | Compare the linked decision and consumer argument even if the return was missing. Both can disagree with the requested value while still agreeing with each other. |
| What returned? | Keep the observed output and its provider verdict. An output beyond a missing input remains visible with `?`. A refusal carries no consumer or output claim. |

In the observation's `values` map an absent key means the event is missing.
A present `null` means the event exists but the producer withheld its code.
Only an unassessed value can be withheld. The saved replay below explicitly
allowed the client's public decision and label codes for gap and refusal cases.

**Readiness criterion.** Change a role and recompute the selection and pair
digests. Replay with the independently retained export pins must fail, including
when two valid roles trade places. A caller cannot discard the pins and keep
passport claims. See [regression cases](../tests/test_symbol_bindings.py).

Only `provider_reported` observations with admission `not_evaluated` qualify.
Git revisions come from the operator. Each receipt separately identifies
the prepared inputs, binary and evidence digests. The consumer checks
consistency with the pinned bytes. It has no independent knowledge of the
build process or raw journal. Authenticating the producer and distributing
pins remain open requirements before any automated integration.

### Saved variant replay

The [#58](https://github.com/0al-spec/SpecLink/pull/58) `declared-lean`
variant at `3799471f8ddc` and [#59](https://github.com/0al-spec/SpecLink/pull/59)
`spec-object` at `98dbdf3a3ef4` shared 55 module IDs and all three earlier
bound IDs. `Binding.callAsFunction(_:)` existed on both sides. Its additional
`prepare` binding and nine owner entries were visible only on the second side.
Replaying the exports with and without the old selections produced identical
Markdown. Substituted role, wrong line and stale selection controls all failed.

Each build supplied nine deliberate cases. In `masked` the renderer received
`standard` after an `express` decision but returned `EXPRESS`. In `output` it
received `express` and returned `STANDARD`. In `gap` a visible `EXPRESS` left
delivery unknown. These cases exercise the diagnostic and do not estimate a
product failure rate.

[producer]: https://github.com/0al-spec/SpecLink/blob/7f125c8c4e8b3b59308eccca5f969505e45b710e/Experiments/SymbolBindings/README.md

## Development replay · Swift 6.4

These historical replays use `--unverified-selection`. The `ParcelKit`
graphs include internal declarations, with Debug settings
on arm64 macOS. Each `priority-service` selection contains 11 addresses
from the local passport, signatures, binding and catalog checks.

| Pair | Module before → after | Shared module IDs | Shared selected IDs |
|---|---:|---:|---:|
| [SpecLink #56](https://github.com/0al-spec/SpecLink/pull/56) · `d54d0637 → d5374020` | 76 → 74 | 68 | 9/11 |
| [SpecLink #57](https://github.com/0al-spec/SpecLink/pull/57) · `d5374020 → 90fa5723`, ordinary client | 74 → 74 | 74 | 11/11 |
| Same pair, [staged macro variant][patch] on the head | 74 → 112 | 53 | 10/11 |

In #56 the input changed from [FlowRequest][before] to [ParcelOrder][after].
Both the input type and `chooseService(_:)` acquired different IDs despite
the unchanged function name. `renderLabel(_:)` kept its ID at lines 51 → 50.

In #57 the ordinary client tree stayed unchanged. The [experiment][stage]
copies the client and patches it. There the owner of `callAsFunction(_:)`
changes from `DispatchSpecFlow.Binding` to `Binding`. The two declarations
remain unpaired. This observation says nothing about merge readiness.

[before]: https://github.com/0al-spec/SpecLink/blob/d54d0637be51f7ce3c8826341e03884c59290e89/Examples/BoundDispatch/Sources/ParcelKit/Label.swift#L16-L26
[after]: https://github.com/0al-spec/SpecLink/blob/d537402061f0da7f7aa124d5345a6d37b6b810f3/Examples/BoundDispatch/Sources/ParcelKit/Label.swift#L16-L24
[stage]: https://github.com/0al-spec/SpecLink/blob/90fa5723844620c3792eaf6f507d8755536c5f3e/Experiments/ObservedFlow/check.py#L21-L27
[patch]: https://github.com/0al-spec/SpecLink/blob/90fa5723844620c3792eaf6f507d8755536c5f3e/Experiments/ObservedFlow/fixture.patch#L7-L8
