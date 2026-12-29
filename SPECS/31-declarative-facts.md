# Bounded declared relations: offline contract

## Scope

`hyperreview.declarative_facts` defines an independent, model-free contract for
extracting selected relationships from JSON bytes. Intake can invoke it only
with an explicit operator grant; the resulting facts remain in the private
evidence pack and local intake preview. They are not yet included in the model
request, generated review or publication. It does not load repository-supplied adapters.
YAML, large registries, before/after delta extraction and automatic graph
generation are outside this slice.

An operator-owned `Grant` binds one exact path and a bounded tuple of reviewed
`RelationRule` values. Each rule names JSON Pointers to subject, predicate,
object and object kind, plus allowed predicates and object kinds. Source content
cannot issue or expand that grant. A caller must independently authenticate the
grant and establish that the bytes are a regular blob from the given pinned Git
tree and side before invoking this contract. The path and revision in the return
value are assertions supplied by that caller; this function does not verify Git.

The function checks the supplied SHA-256 against the input bytes, rejects unsafe,
operator and sensitive paths, limits input to 64 KiB, limits JSON nesting to 32
and rules to 32, and rejects duplicate keys, nonstandard numeric constants,
invalid UTF-8 and recognized sensitive content in both serialized text and all
decoded keys and strings. It reads only explicitly
selected values and emits identifier-shaped scalars; it never returns source
text. Any invalid or missing selection rejects the whole result. Stable sanitized
error codes distinguish missing fields, hash mismatches, sensitive content,
document limits and invalid grants without including source content. These constraints are not a proof that all
sensitive data has been detected, and the module alone is not a security sandbox.

Each result is labelled `declared_relation` and includes source path, pinned
revision, side, input digest, the four exact JSON Pointers and coverage
`selected_fields`. This coverage does not claim complete source interpretation.
It says neither that the object exists nor that the assertion is correct,
approved, executable or observed. A downstream adapter must independently
resolve and verify references and distinguish mismatch, unavailable and omitted
evidence; missing or invalid input must not become a claim of absence.

## Evidence and limitations

`tests/fixtures/declarative_evidence/` contains exact proposal-node blobs from
SpecGraph #970 and #971 at the pinned head revisions. The focused tests verify
the selected declared relations, identities and source pointers, and reject
changed bytes, forbidden paths, missing fields, disallowed relation types,
duplicate keys, sensitive text, excess nesting and oversized inputs. These
fixtures are development examples, not blind evaluation or proof that the
reviewer can ingest the full PR. No model or live worker is invoked.

Broader formats require separate authority, parsing and confidentiality review.

## Opt-in intake grant

The `--declarative-grants` option for `review`, `review-historical` and
`worker-config` accepts an owner-private JSON file in an owner-private directory.
Worker configuration stores the validated grant; an ordinary configuration has
no such authority. Changing a grant changes the worker candidate identity.
The file must be controlled by the operator, never read from the PR checkout.

The JSON value is a list of at most eight exact grants. Each grant names an
allowlisted repository, PR number, pinned side and revision, changed JSON path,
and one to eight rules using the `RelationRule` field names. It is valid only
for the configured repository and matching PR/revision. Intake checks the
changed-path inventory, rejects unsafe/non-regular paths and reads a bounded
blob from the pinned tree. It verifies the Git blob ID and SHA-256 before
extracting selected fields. A grant is not authorization for unlisted PRs,
other revisions, arbitrary files, free text or network references.

Example grant structure (identifiers and revision are illustrative):

```json
[{"repository":"OWNER/REPO","pr":123,"side":"after",
  "revision":"0000000000000000000000000000000000000000",
  "path":"nodes/proposal.json","rules":[{
    "subject":"/proposal/handle","predicate":"/links/0/kind",
    "object":"/links/0/target","object_kind":"/links/0/target_kind",
    "permitted_predicates":["derived_from"],
    "permitted_object_kinds":["intent"]}]}]
```

The evidence entry identifies `operator-declarative-intake.v1`, the operator-grant digest, source side, revision,
path, Git blob ID, SHA-256, field pointers and extracted relations, or a bounded
omission code. The digest identifies the grant contents; it is not itself proof
of operator authorization. Compare it with the separately retained private
config. Source bytes are not retained in the declarative entry. A filtered path
can still appear as `unsupported_format` in the model request because only the
separate field-granted evidence was collected; it was not granted as raw source.
When the evidence budget cannot fit even an individual omission entry, intake
continues and sets `scope.declarative_evidence_limited` to `true`; the preview
reports that some granted evidence was omitted. A missing entry must not be
interpreted as an absence of declarations.

## Model request and presentation

For an all-eligible-sources request, the adapter can include bounded selected
facts as `declared_facts`, carrying both Git blob identity and JSON Pointers.
An operator-selected path slice does not carry these facts. No raw JSON document
is added. Facts that cannot fit the request budget are omitted with a bounded
reason. This feature remains disabled unless the operator grants intake above.

The model may cite one fact as a `declared_relation`, copying its subject and
object exactly. The resulting `.hcs` preserves the predicate and the review
links the pinned file alongside all four field pointers. The link opens the
file, not an automatically highlighted JSON Pointer. Such a declaration is not
proof that its target exists or that a call happened. Source verification and
the grant occur at intake; downstream digests bind the transformed record and
do not independently re-read the blob. A request still requires ordinary source
records to support architecture nodes.
