# Bounded declared relations: offline contract

## Scope

`hyperreview.declarative_facts` defines an independent, model-free contract for
extracting selected relationships from JSON bytes. It is not wired into intake,
the model request, worker, publication or runtime configuration. It grants no
additional repository access and does not load repository-supplied adapters.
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

Before any operational integration, independently review schema/grant
authority, parser resource limits and confidentiality; define observable
omission handling and an authenticated pinned-blob boundary. A separate change
must implement and validate those boundaries and any broader format support.
