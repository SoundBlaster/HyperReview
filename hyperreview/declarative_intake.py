"""Operator-granted, revision-bound collection of declared JSON relations."""

import re

from . import declarative_facts, intake

MAX_GRANTS = 8
MAX_RULES = 8
POLICY = "operator-declarative-intake.v1"
_REVISION = re.compile(r"[0-9a-f]{40}\Z")
_RULE_KEYS = frozenset(("subject", "predicate", "object", "object_kind",
                        "permitted_predicates", "permitted_object_kinds"))


def _invalid():
    raise intake.IntakeError("Declarative intake grant is invalid")


def validate_grants(grants, repositories):
    """Validate operator configuration before contacting GitHub or reading blobs."""
    if type(grants) is not list or not 1 <= len(grants) <= MAX_GRANTS:
        _invalid()
    if type(repositories) not in (list, tuple, set, frozenset):
        _invalid()
    identities = set()
    for grant in grants:
        if type(grant) is not dict or set(grant) != {"repository", "pr", "revision", "side", "path", "rules"}:
            _invalid()
        repo, pr, revision, side, path, rules = (grant[k] for k in
            ("repository", "pr", "revision", "side", "path", "rules"))
        if (type(repo) is not str or repo not in repositories or repo not in intake.ALLOWLIST
                or type(pr) is not int or pr <= 0 or type(revision) is not str
                or _REVISION.fullmatch(revision) is None or side not in ("before", "after")
                or type(path) is not str or len(path) > 1024 or not path.endswith(".json")
                or intake.exclusion(path) not in (None, "unsupported_format")
                or type(rules) is not list or not 1 <= len(rules) <= MAX_RULES):
            _invalid()
        identity = (repo, pr, revision, side, path)
        if identity in identities:
            _invalid()
        identities.add(identity)
        for rule in rules:
            if type(rule) is not dict or set(rule) != _RULE_KEYS:
                _invalid()
            for field in ("subject", "predicate", "object", "object_kind"):
                pointer = rule[field]
                if (type(pointer) is not str or not pointer.startswith("/") or len(pointer) > 512
                        or any(ord(char) < 32 or ord(char) == 127 for char in pointer)
                        or re.search(r"~(?![01])", pointer)):
                    _invalid()
            for field in ("permitted_predicates", "permitted_object_kinds"):
                values = rule[field]
                if (type(values) is not list or not 1 <= len(values) <= MAX_RULES
                        or not all(declarative_facts._identifier(value) for value in values)
                        or len(set(values)) != len(values)):
                    _invalid()
    return grants


def collect_facts(api, repo, number, merge_base, head, before_tree, after_tree, inventory, grants):
    """Extract only granted changed paths from the corresponding pinned tree."""
    outcomes = []
    for spec in grants:
        if (spec["repository"], spec["pr"]) != (repo, number):
            continue
        side, path, revision = spec["side"], spec["path"], spec["revision"]
        record = {"path": path, "revision": revision, "side": side,
                  "policy": POLICY, "grant_digest": intake.digest(spec), "status": "omitted", "reason": None,
                  "git_blob_sha": None, "content_sha256": None, "facts": []}
        expected = merge_base if side == "before" else head
        if revision != expected:
            record["reason"] = "revision_mismatch"
        elif not any(item.get("status") != "context" and item.get(side + "_path") == path
                     for item in inventory):
            record["reason"] = "not_in_change_inventory"
        else:
            tree = before_tree if side == "before" else after_tree
            source, error = intake.source(api, repo, revision, path, tree, declarative_facts.MAX_BYTES)
            if error:
                record["reason"] = error
            else:
                rules = tuple(declarative_facts.RelationRule(
                    rule["subject"], rule["predicate"], rule["object"], rule["object_kind"],
                    tuple(rule["permitted_predicates"]), tuple(rule["permitted_object_kinds"]))
                    for rule in spec["rules"])
                try:
                    record["facts"] = declarative_facts.extract(
                        source["content"].encode("utf-8"), path=path, revision=revision, side=side,
                        expected_sha256=source["content_sha256"], grant=declarative_facts.Grant(path, rules))
                except declarative_facts.DeclarativeEvidenceError as error:
                    record["reason"] = error.code
                else:
                    record.update(status="extracted", git_blob_sha=source["git_blob_sha"],
                                  content_sha256=source["content_sha256"])
        outcomes.append(record)
    return outcomes
