"""Project explicitly granted declared relations into bounded model evidence."""

import re

from . import configuration_evidence, declarative_facts, intake

MAX_FACTS = 64
_HEX40 = re.compile(r"[0-9a-f]{40}\Z")
_HEX64 = re.compile(r"[0-9a-f]{64}\Z")
_POINTERS = ("subject_pointer", "predicate_pointer", "object_pointer", "object_kind_pointer")
_VALUES = ("subject", "predicate", "object", "object_kind")


def _valid_pointer(value):
    return (type(value) is str and value.startswith("/") and len(value) <= 512
            and not re.search(r"~(?![01])|[\x00-\x1f\x7f]", value))


def validate(fact, request):
    """Check the typed reference; blob membership is established at intake."""
    fields = {"id", "side", "path", "revision", "git_blob_sha", "content_sha256", *_VALUES, *_POINTERS}
    if type(fact) is not dict or set(fact) != fields:
        raise ValueError("Declared fact fields are invalid")
    side, path = fact["side"], fact["path"]
    if (side not in ("before", "after") or type(path) is not str or not path.endswith(".json")
            or intake.exclusion(path) not in (None, "unsupported_format")
            or fact["revision"] != request["merge_base_sha" if side == "before" else "head_sha"]
            or type(fact["git_blob_sha"]) is not str or not _HEX40.fullmatch(fact["git_blob_sha"])
            or type(fact["content_sha256"]) is not str or not _HEX64.fullmatch(fact["content_sha256"])
            or not all(declarative_facts._identifier(fact[k]) for k in _VALUES)
            or not all(_valid_pointer(fact[k]) for k in _POINTERS)
            or any(configuration_evidence._SECRET_KEY.search(fact[k])
                   or configuration_evidence.contains_sensitive_content(fact[k]) for k in _VALUES + _POINTERS)
            or fact["id"] != "src_" + intake.digest({k: v for k, v in fact.items() if k != "id"})):
        raise ValueError("Declared fact provenance is invalid")
    return fact


def project(pack):
    result = []
    for entry in pack.get("declarative_evidence", []):
        if entry["status"] != "extracted":
            continue
        if not any(row.get("status") != "context" and row.get(entry["side"] + "_path") == entry["path"]
                   for row in pack["files"]):
            raise ValueError("Declared fact is not a changed path")
        for relation in entry["facts"]:
            source = relation["source"]
            if (relation["kind"] != "declared_relation" or source["coverage"] != "selected_fields"
                    or any(source[k] != entry[k] for k in ("path", "revision", "side", "content_sha256"))):
                raise ValueError("Declared fact is not bound to its evidence")
            item = {k: entry[k] for k in ("side", "path", "revision", "git_blob_sha", "content_sha256")}
            item.update({k: relation[k] for k in _VALUES})
            item.update({k: source[k] for k in _POINTERS})
            item["id"] = "src_" + intake.digest(item)
            validate(item, pack)
            result.append(item)
    if len(result) > MAX_FACTS or len({item["id"] for item in result}) != len(result):
        raise ValueError("Declared facts exceed limits or are duplicated")
    return sorted(result, key=lambda item: item["id"])
