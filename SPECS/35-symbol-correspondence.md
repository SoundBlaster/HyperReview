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

The selection is supplied externally. Its role labels and relevance remain
operator claims. In this mode the JSON lists the union of selected IDs and
preserves both graph occurrences even if one selection drops an ID. Counts
for the whole module remain separate. A signature candidate stays a candidate.

## Development replay · Swift 6.4

The `ParcelKit` graphs include internal declarations, with Debug settings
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
