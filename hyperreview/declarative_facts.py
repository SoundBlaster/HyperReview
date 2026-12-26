"""Bounded extraction of explicitly granted JSON relationships.

The caller must authenticate the grant and verify the blob against the pinned
repository tree. This module does not open files or make network requests.
Its digest check binds output to supplied bytes; it is not Git-tree verification.
"""

from dataclasses import dataclass
import hashlib
import json
import re

from . import configuration_evidence, intake

MAX_BYTES = 65536
MAX_DEPTH = 32
MAX_RULES = 32
MAX_IDENTIFIER = 192
_REVISION = re.compile(r"[0-9a-f]{40}\Z")
_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:#-]*\Z")
_INDEX = re.compile(r"(?:0|[1-9][0-9]*)\Z")


class DeclarativeEvidenceError(ValueError):
    """Sanitized rejection; no source content is included in the message."""

    def __init__(self, code):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class RelationRule:
    subject: str
    predicate: str
    object: str
    object_kind: str
    permitted_predicates: tuple[str, ...]
    permitted_object_kinds: tuple[str, ...]


@dataclass(frozen=True)
class Grant:
    """Operator-owned exact path and field grant, not repository-provided input."""
    path: str
    rules: tuple[RelationRule, ...]


def _reject(code="invalid_input"):
    raise DeclarativeEvidenceError(code)


def _identifier(value):
    return (type(value) is str and 0 < len(value) <= MAX_IDENTIFIER
            and _IDENTIFIER.fullmatch(value) is not None and ".." not in value
            and "://" not in value)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            _reject("invalid_document")
        result[key] = value
    return result


def _check_depth(text):
    depth = 0
    quoted = False
    escape = False
    for char in text:
        if quoted:
            if escape:
                escape = False
            elif char == "\\":
                escape = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > MAX_DEPTH:
                _reject("document_limit")
        elif char in "]}":
            depth -= 1
            if depth < 0:
                _reject("invalid_document")


def _reject_sensitive_decoded(document):
    # Scan every decoded key and value, including unselected fields. JSON
    # escapes can otherwise hide a known secret from the raw-text scan.
    pending = [document]
    while pending:
        value = pending.pop()
        if type(value) is dict:
            pending.extend(value.keys())
            pending.extend(value.values())
        elif type(value) is list:
            pending.extend(value)
        elif type(value) is str:
            if (configuration_evidence._SECRET_KEY.search(value)
                    or configuration_evidence.contains_sensitive_content(value)):
                _reject("sensitive_content")


def _pointer(document, pointer):
    if type(pointer) is not str or not pointer.startswith("/") or len(pointer) > 512:
        _reject("invalid_grant")
    current = document
    for part in pointer[1:].split("/"):
        if re.search(r"~(?![01])", part):
            _reject("invalid_grant")
        part = part.replace("~1", "/").replace("~0", "~")
        if type(current) is dict and part in current:
            current = current[part]
        elif type(current) is list and _INDEX.fullmatch(part) and int(part) < len(current):
            current = current[int(part)]
        else:
            _reject("missing_field")
    return current


def extract(blob, *, path, revision, side, expected_sha256, grant):
    """Return declared relations only; reject the complete extraction on error."""
    if (type(grant) is not Grant or type(path) is not str or path != grant.path
            or not path.endswith(".json") or intake.exclusion(path) not in (None, "unsupported_format")
            or type(grant.rules) is not tuple or not 1 <= len(grant.rules) <= MAX_RULES):
        _reject("invalid_grant")
    if (type(revision) is not str or _REVISION.fullmatch(revision) is None
            or side not in ("before", "after") or type(expected_sha256) is not str
            or _DIGEST.fullmatch(expected_sha256) is None or type(blob) is not bytes):
        _reject("invalid_provenance")
    if len(blob) > MAX_BYTES:
        _reject("document_limit")
    if hashlib.sha256(blob).hexdigest() != expected_sha256:
        _reject("digest_mismatch")
    try:
        text = blob.decode("utf-8")
        if configuration_evidence._SECRET_KEY.search(text) or configuration_evidence.contains_sensitive_content(text):
            _reject("sensitive_content")
        _check_depth(text)
        document = json.loads(text, object_pairs_hook=_unique_object,
                              parse_constant=lambda _: _reject("invalid_document"))
        _reject_sensitive_decoded(document)
        facts = []
        for rule in grant.rules:
            if (type(rule) is not RelationRule or type(rule.permitted_predicates) is not tuple
                    or not rule.permitted_predicates or len(rule.permitted_predicates) > MAX_RULES
                    or not all(_identifier(value) for value in rule.permitted_predicates)
                    or type(rule.permitted_object_kinds) is not tuple or not rule.permitted_object_kinds
                    or len(rule.permitted_object_kinds) > MAX_RULES
                    or not all(_identifier(value) for value in rule.permitted_object_kinds)):
                _reject("invalid_grant")
            subject = _pointer(document, rule.subject)
            predicate = _pointer(document, rule.predicate)
            target = _pointer(document, rule.object)
            target_kind = _pointer(document, rule.object_kind)
            if not all(_identifier(value) for value in (subject, predicate, target, target_kind)):
                _reject("invalid_field")
            if predicate not in rule.permitted_predicates or target_kind not in rule.permitted_object_kinds:
                _reject("disallowed_relation")
            facts.append({"kind": "declared_relation", "subject": subject, "predicate": predicate,
                          "object": target, "object_kind": target_kind,
                          "source": {"path": path, "revision": revision,
                          "side": side, "content_sha256": expected_sha256,
                          "subject_pointer": rule.subject, "predicate_pointer": rule.predicate,
                          "object_pointer": rule.object, "object_kind_pointer": rule.object_kind,
                          "coverage": "selected_fields"}})
        return facts
    except DeclarativeEvidenceError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError, ValueError, TypeError):
        _reject("invalid_document")
