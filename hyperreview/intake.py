"""Read-only GitHub intake. Source remains data, never executable instructions."""

import base64
import difflib
import hashlib
import html
import json
import os
from pathlib import Path, PurePosixPath
import re
import selectors
import subprocess
import time
from datetime import datetime, timezone
from urllib.parse import quote
from uuid import uuid4

from . import __version__
from . import changed_source, configuration_evidence


ALLOWLIST = frozenset(("0al-spec/SpecGraph", "0al-spec/Hypercode",
                       "SoundBlaster/SessionMonitor", "SoundBlaster/Hunter",
                       "SoundBlaster/BuildHunter"))
AUTHOR = "SoundBlaster"
MAX_FILES = 30
MAX_CONTEXT_FILES = 8
MAX_CONTEXT_BYTES = 65536
MAX_PROSE_BYTES = 87381
MAX_BYTES = 262144
DEADLINE_SECONDS = 300
API_BYTES = 4 * 1024 * 1024
SCHEMA = "hyperreview.evidence.v2"
POLICY = "own-pr-intake.v6"
EXTENSIONS = frozenset((".py", ".swift", ".rs", ".ts", ".tsx", ".js", ".jsx",
                        ".c", ".h", ".cpp", ".hpp", ".m", ".mm", ".md", ".hc"))
OPERATOR_FILES = frozenset(("agents.md", "claude.md", "skill.md", "mcp.json"))


class IntakeError(Exception):
    pass


class EvidenceLimitError(IntakeError):
    """Required evidence metadata cannot fit the fixed encoded byte budget."""


def encoded(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class GitHub:
    def __init__(self):
        self.deadline = time.monotonic() + DEADLINE_SECONDS

    def get(self, endpoint, query="."):
        # Fixed executable, argv and github.com host; no shell or PR checkout.
        if time.monotonic() >= self.deadline:
            raise IntakeError("GitHub read deadline exceeded")
        command = ["gh", "api", "--hostname", "github.com", endpoint, "--jq", query]
        try:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as error:
            raise IntakeError("GitHub CLI is unavailable") from error
        streams = selectors.DefaultSelector()
        output = bytearray()
        size = 0
        call_deadline = min(self.deadline, time.monotonic() + 60)
        try:
            for pipe in (process.stdout, process.stderr):
                os.set_blocking(pipe.fileno(), False)
                streams.register(pipe, selectors.EVENT_READ)
            while streams.get_map():
                remaining = call_deadline - time.monotonic()
                if remaining <= 0:
                    raise IntakeError("GitHub read deadline exceeded")
                for key, _ in streams.select(timeout=min(remaining, 1)):
                    chunk = os.read(key.fileobj.fileno(), 65536)
                    if not chunk:
                        streams.unregister(key.fileobj)
                        continue
                    size += len(chunk)
                    if size > API_BYTES:
                        raise IntakeError("GitHub response exceeded the intake limit")
                    if key.fileobj is process.stdout:
                        output.extend(chunk)
            remaining = call_deadline - time.monotonic()
            if remaining <= 0:
                raise IntakeError("GitHub read deadline exceeded")
            if process.wait(timeout=remaining) != 0:
                raise IntakeError("GitHub read failed; verify authentication and repository access")
            return json.loads(output)
        except (ValueError, subprocess.TimeoutExpired) as error:
            raise IntakeError("GitHub returned invalid data or exceeded the deadline") from error
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            streams.close()
            process.stdout.close()
            process.stderr.close()


def metadata(api, repo, number):
    return api.get(
        f"repos/{repo}/pulls/{number}",
        "{number,state,draft,author:.user.login,base_repo:.base.repo.full_name,"
        "head_repo:.head.repo.full_name,base_sha:.base.sha,head_sha:.head.sha,"
        "merged_at,merge_commit_sha}",
    )


def eligible(repo, number, pr, account):
    if repo not in ALLOWLIST or number <= 0:
        raise IntakeError("Repository or PR is outside the initial operator policy")
    if account != AUTHOR:
        raise IntakeError("Authenticated GitHub account differs from the configured author")
    # Keep metadata-only tracking usable in its isolated MLflow runtime, which
    # does not install the core CLI's SpecificationCore policy dependency.
    from .pr_eligibility import PullRequestEligibilityContext, PullRequestMetadataEligibility

    context = PullRequestEligibilityContext(
        requested_number=number,
        requested_repository=repo,
        configured_author=AUTHOR,
        number=pr.get("number"),
        author=pr.get("author"),
        state=pr.get("state"),
        draft=pr.get("draft"),
        base_repository=pr.get("base_repo"),
        head_repository=pr.get("head_repo"),
    )
    if not PullRequestMetadataEligibility().is_satisfied_by(context):
        raise IntakeError("PR is ineligible: require configured author, same repository, open and non-draft")
    for name in ("base_sha", "head_sha"):
        if not re.fullmatch(r"[0-9a-f]{40}", pr.get(name, "")):
            raise IntakeError("PR has an invalid revision identity")


def historical_eligible(repo, number, pr, account):
    if repo not in ALLOWLIST or number <= 0:
        raise IntakeError("Repository or PR is outside the initial operator policy")
    if account != AUTHOR:
        raise IntakeError("Authenticated GitHub account differs from the configured author")
    from .pr_eligibility import (HistoricalPullRequestEligibility,
                                 HistoricalPullRequestEligibilityContext)

    context = HistoricalPullRequestEligibilityContext(
        requested_number=number,
        requested_repository=repo,
        configured_author=AUTHOR,
        number=pr.get("number"),
        author=pr.get("author"),
        state=pr.get("state"),
        draft=pr.get("draft"),
        base_repository=pr.get("base_repo"),
        head_repository=pr.get("head_repo"),
        merged_at=pr.get("merged_at"),
        merge_commit_sha=pr.get("merge_commit_sha"),
    )
    if not HistoricalPullRequestEligibility().is_satisfied_by(context):
        raise IntakeError("Historical PR is ineligible: require a merged, non-draft same-repository PR")
    for name in ("base_sha", "head_sha", "merge_commit_sha"):
        if not re.fullmatch(r"[0-9a-f]{40}", pr.get(name, "")):
            raise IntakeError("PR has an invalid revision identity")


def exclusion(path):
    if not isinstance(path, str) or not path or any(ord(c) < 32 or ord(c) == 127 for c in path):
        return "invalid_path"
    parts = path.split("/")
    if path.startswith("/") or any(part in ("", ".", "..") for part in parts):
        return "invalid_path"
    lowered = [part.lower() for part in parts]
    name = lowered[-1]
    if (name in OPERATOR_FILES or any(part in (".codex", ".agents", ".claude", ".ssh", ".aws")
                                      for part in lowered)):
        return "operator_file"
    if (any(part.startswith(".env") or re.search(r"secret|credential|password|token", part)
            for part in lowered) or PurePosixPath(name).suffix in (".pem", ".key", ".p12", ".pfx")):
        return "sensitive_path"
    if PurePosixPath(name).suffix not in EXTENSIONS:
        return "unsupported_format"
    return None


def _source_exclusion(path):
    reason = exclusion(path)
    if configuration_evidence.accepts_path(path, reason):
        return None
    return reason


def file_priority(item):
    """Apply the same bounded selection order during intake and normalization."""
    path = item["after_path"] or item["before_path"]
    rank, path = source_priority(path)
    # A new provider must not disappear behind whole modified consumers. Keep
    # existing evidence-family and changed-before-context ordering; this is no
    # dependency inference, and does not enlarge the file or byte budgets.
    new_material = item.get("before_path") is None and rank in (2, 4)
    return item.get("status") == "context", rank, not new_material, path


def source_priority(path):
    if PurePosixPath(path).suffix in (".hc", ".hcs"):
        rank = 0
    elif configuration_evidence.accepts_path(path, exclusion(path)):
        rank = 1
    elif PurePosixPath(path).suffix == ".md":
        rank = 4
    elif (any(part.lower() in ("test", "tests", "fixtures") for part in path.split("/"))
          or PurePosixPath(path).name.startswith("test_")):
        rank = 3
    else:
        rank = 2
    return rank, path


def _context_record(path, before_tree, after_tree, reason):
    return {"before_path": path if path in before_tree else None,
            "after_path": path if path in after_tree else None,
            "status": "context", "context_reason": reason,
            "sources": [], "omissions": [], "configuration_evidence": []}


def _architecture_context(inventory, before_tree, after_tree):
    """Find companions or one map in an enclosing directory, never a sibling snapshot."""
    paths = {path for item in inventory for path in
             (item["before_path"], item["after_path"]) if path}
    if not paths:
        return []
    available = before_tree.keys() | after_tree.keys()
    maps = sorted(path for path in paths if path.endswith((".hc", ".hcs")))
    candidates = set()
    if maps:
        for path in maps:
            companion = str(PurePosixPath(path).with_suffix(
                ".hcs" if path.endswith(".hc") else ".hc"))
            if companion in available and companion not in paths:
                candidates.add(companion)
    else:
        parents = [PurePosixPath(item).parent.parts for item in sorted(paths)[:MAX_FILES]]

        def distance(path):
            parent = PurePosixPath(path).parent.parts
            common = max((len(os.path.commonprefix([parent, other]))
                          for other in parents), default=0)
            return -common, len(parent), path

        existing = [path for path in available if path.endswith(".hc")
                    and _source_exclusion(path) is None
                    and any(other[:len(PurePosixPath(path).parent.parts)] ==
                            PurePosixPath(path).parent.parts for other in parents)
                    and not set(part.lower() for part in path.split("/")) &
                    {"tests", "fixtures", "examples", "vendor", "node_modules", "target", ".build"}]
        if existing:
            path = min(existing, key=distance)
            candidates.add(path)
            companion = str(PurePosixPath(path).with_suffix(".hcs"))
            if companion in available:
                candidates.add(companion)
    return [_context_record(path, before_tree, after_tree, "existing_hypercode")
            for path in sorted(candidates)[:MAX_CONTEXT_FILES]
            if _source_exclusion(path) is None]


_SOURCE_PATH = re.compile(
    r"(?<![A-Za-z0-9_./-])([A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*"
    r"\.(?:py|swift|rs|ts|tsx|js|jsx|c|h|cpp|hpp|m|mm|md|hc|hcs|toml|json|yaml|yml))"
    r"(?=$|[^A-Za-z0-9_./-])"
)


def _referenced_context(inventory, before_tree, after_tree):
    """One non-recursive hop over literal repo paths; never execute declarations."""
    known = {path for item in inventory for path in
             (item["before_path"], item["after_path"]) if path}
    candidates = set()
    for item in inventory:
        if item["status"] == "context":
            continue
        for record in item["sources"]:
            path = record["path"]
            if not (path.endswith((".md", ".hc")) or
                    configuration_evidence.accepts_path(path, exclusion(path))):
                continue
            entries = before_tree if record["side"] == "before" else after_tree
            candidates.update(value for value in _SOURCE_PATH.findall(record["content"])
                              if value in entries and value not in known
                              and _source_exclusion(value) is None)
    remaining = MAX_CONTEXT_FILES - sum(item["status"] == "context" for item in inventory)
    # A literal reference to a map also permits its same-basename companion;
    # this is not a recursive walk over the map's own declarations.
    for path in tuple(candidates):
        if path.endswith((".hc", ".hcs")):
            companion = str(PurePosixPath(path).with_suffix(
                ".hcs" if path.endswith(".hc") else ".hc"))
            if companion in (before_tree.keys() | after_tree.keys()) and companion not in known:
                if _source_exclusion(companion) is None:
                    candidates.add(companion)
    return [_context_record(path, before_tree, after_tree, "explicit_source_reference")
            for path in sorted(candidates, key=source_priority)[:max(0, remaining)]]


def _context_excerpt(record, inventory, budget):
    """Keep one line-preserving window when a referenced file cannot fit whole.

    Literal symbol hints are navigation only. A window never establishes the
    whole definition, call graph or correctness of the author's reference.
    """
    if record["content_bytes"] <= budget:
        return record, None
    names = []
    hint_texts = []
    fallback_texts = []
    path_pattern = re.compile(re.escape(record["path"]) + r"(?:::([A-Za-z_]\w*))?")
    for item in inventory:
        if item["status"] == "context":
            continue
        before = "\n".join(value["content"] for value in item["sources"] if value["side"] == "before")
        after = "\n".join(value["content"] for value in item["sources"] if value["side"] == "after")
        delta = difflib.unified_diff(before.splitlines(), after.splitlines(), n=0)
        hint_texts.append("\n".join(line[1:] for line in delta
                                    if line.startswith("+") and not line.startswith("+++")))
        for source_record in item["sources"]:
            if source_record["side"] == record["side"]:
                fallback_texts.append(source_record["content"])
    # Added declarations select navigation targets on both source sides; their
    # presence in a before blob is still checked independently by reading it.
    for content in hint_texts + fallback_texts:
        for match in path_pattern.finditer(content):
            if match.group(1) and match.group(1) not in names:
                names.append(match.group(1))
            tail = content[match.end():match.end() + 240].split("}", 1)[0]
            symbol = re.search(r'"symbol"\s*:\s*"([A-Za-z_][A-Za-z0-9_.]*)"', tail)
            if symbol and symbol.group(1).split(".")[-1] not in names:
                names.append(symbol.group(1).split(".")[-1])
    parts = record["content"].split("\n")
    lines = [part + "\n" for part in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    hits = []
    for name in names:
        definitions = [index for index, line in enumerate(lines) if re.search(
            r"\b(?:def|class|fn|func|function)\s+" + re.escape(name) + r"\b", line)]
        if definitions:
            hits = definitions
            break
    if not hits:
        for name in names:
            hits = [index for index, line in enumerate(lines) if re.search(
                r"\b" + re.escape(name) + r"\b", line)]
            if hits:
                break
    center = hits[0] if hits else 0
    lower, upper = max(0, center - 4), min(len(lines), center + 60)
    while upper > center and len("".join(lines[lower:upper]).encode("utf-8")) > budget:
        upper -= 1
    if upper <= center:
        return None, "context_byte_limit"
    content = "".join(lines[lower:upper])
    return {**record, "content": content, "content_bytes": len(content.encode("utf-8")),
            "content_sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            "line_start": lower + 1, "line_end": upper}, "context_excerpted"


def _admit_context(pack, candidates):
    """Optional metadata must not turn an otherwise usable pack into failure."""
    admitted = []
    for item in candidates:
        pack["files"].append(item)
        if len(encoded(pack)) + 1024 > MAX_BYTES:
            pack["files"].pop()
            # This flag is preallocated; False -> True cannot grow the pack.
            pack["scope"]["context_inventory_limited"] = True
        else:
            admitted.append(item)
    return admitted


def tree(api, repo, sha):
    response = api.get(f"repos/{repo}/git/trees/{sha}?recursive=1")
    if response.get("truncated") is not False:
        raise IntakeError("GitHub tree inventory is incomplete; intake stopped")
    return {entry["path"]: entry for entry in response["tree"]}


def source(api, repo, revision, path, entries, budget):
    entry = entries.get(path)
    if entry is None:
        return None, "missing_tree_entry"
    if entry.get("type") != "blob" or entry.get("mode") not in ("100644", "100755"):
        return None, "symlink_or_nonregular"
    size = entry.get("size")
    if not isinstance(size, int) or size < 0 or size > budget:
        return None, "input_byte_limit"
    try:
        blob = api.get(f"repos/{repo}/git/blobs/{entry['sha']}")
        if blob.get("encoding") != "base64":
            return None, "unsupported_blob_encoding"
        raw = base64.b64decode("".join(blob["content"].split()), validate=True)
        # Verify the Git object as well as recording a content SHA-256.
        object_sha = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
        if len(raw) != size or object_sha != entry["sha"]:
            return None, "blob_integrity_failure"
        if b"\0" in raw:
            return None, "binary_content"
        text = raw.decode("utf-8")
    except IntakeError:
        return None, "source_read_failure"
    except (ValueError, KeyError, UnicodeError):
        return None, "invalid_or_non_utf8_blob"
    return {
        "revision": revision, "path": path, "git_blob_sha": entry["sha"],
        "content_sha256": hashlib.sha256(raw).hexdigest(), "content_bytes": len(raw),
        "line_start": 1 if text else None,
        "line_end": raw.count(b"\n") + int(not raw.endswith(b"\n")) if raw else None,
        "content": text, "trust": "untrusted_source_data",
        "url": f"https://github.com/{repo}/blob/{revision}/{quote(path, safe='/')}",
    }, None


def _changed_windows(api, repo, merge_base, head, item, before_tree, after_tree):
    """Read a pinned comparison and validate windows against both Git blobs."""
    path = item["after_path"]
    if item["status"] != "modified" or item["before_path"] != path:
        return []
    if path.endswith((".md", ".hc", ".hcs")) or configuration_evidence.accepts_path(path, exclusion(path)):
        return []
    try:
        patches = api.get(
            f"repos/{repo}/compare/{merge_base}...{head}",
            '[.files[] | select(.filename == ' + json.dumps(path) + ') | .patch]',
        )
        if not isinstance(patches, list) or len(patches) != 1:
            return []
        before, error = source(api, repo, merge_base, path, before_tree, changed_source.MAX_BLOB_BYTES)
        if error:
            return []
        after, error = source(api, repo, head, path, after_tree, changed_source.MAX_BLOB_BYTES)
        if error:
            return []
        before["side"], after["side"] = "before", "after"
        return changed_source.windows(patches[0], before, after)
    except IntakeError:
        return []


def _bound_evidence(pack):
    """Fit the complete pack, including omission metadata, before digesting it."""
    if len(encoded(pack)) <= MAX_BYTES:
        return
    # Check observations are optional and must not displace source evidence.
    while pack["checks"] and len(encoded(pack)) > MAX_BYTES:
        pack["checks"].pop()
        if "evidence_byte_limit" not in pack["check_omissions"]:
            pack["check_omissions"].append("evidence_byte_limit")
    # A partial original pair cannot feed a before/after model comparison.
    # Remove those unusable groups first, then reuse source selection priority.
    # Always remove a whole group to avoid creating an asymmetric comparison.
    def removal_priority(item):
        original_pair = item["before_path"] is not None and item["after_path"] is not None
        sides = {record["side"] for record in item["sources"]}
        incomplete_pair = original_pair and sides != {"before", "after"}
        return incomplete_pair, file_priority(item)

    groups = sorted((item for item in pack["files"] if item["sources"]),
                    key=removal_priority, reverse=True)
    for item in groups:
        if len(encoded(pack)) <= MAX_BYTES:
            return
        sides = sorted({record["side"] for record in item["sources"]})
        item["sources"].clear()
        for coverage in item["configuration_evidence"]:
            coverage["coverage"] = "omitted"
            coverage["excerpt_source_ids"] = []
            coverage["omissions"] = [{"line_start": 1,
                                      "line_end": coverage["line_count"],
                                      "reason": "encoded_evidence_byte_limit"}]
        for side in sides:
            omission = {"side": side, "reason": "encoded_evidence_byte_limit"}
            if omission not in item["omissions"]:
                item["omissions"].append(omission)
    if len(encoded(pack)) > MAX_BYTES:
        raise EvidenceLimitError("Evidence metadata exceeds the byte limit")


def _collect(repo, number, api=None, *, historical=False, declarative_grants=None):
    if repo not in ALLOWLIST or number <= 0:
        raise IntakeError("Repository or PR is outside the initial operator policy")
    if declarative_grants is not None:
        from .declarative_intake import validate_grants
        validate_grants(declarative_grants, ALLOWLIST)
    api = api or GitHub()
    account = api.get("user", "{login}")["login"]
    pr = metadata(api, repo, number)
    check_eligibility = historical_eligible if historical else eligible
    check_eligibility(repo, number, pr, account)
    compare_base = pr["base_sha"]
    if historical:
        merged_commit = api.get(
            f"repos/{repo}/commits/{pr['merge_commit_sha']}",
            "{parents:[.parents[].sha]}",
        )
        parents = merged_commit.get("parents") if type(merged_commit) is dict else None
        compare_base = parents[0] if type(parents) is list and parents else None
        if type(compare_base) is not str or not re.fullmatch(r"[0-9a-f]{40}", compare_base):
            raise IntakeError("Merged PR has no valid first-parent baseline")
    compare = api.get(
        f"repos/{repo}/compare/{compare_base}...{pr['head_sha']}",
        "{merge_base_sha:.merge_base_commit.sha,files:[.files[]|{filename,previous_filename,status}]}",
    )
    merge_base = compare["merge_base_sha"]
    if not re.fullmatch(r"[0-9a-f]{40}", merge_base):
        raise IntakeError("Comparison has an invalid merge-base identity")
    files = compare["files"]
    before_tree = tree(api, repo, merge_base)
    after_tree = tree(api, repo, pr["head_sha"])
    def has_hcs_file(entries):
        return any(path.endswith(".hcs") and entry.get("type") == "blob"
                   and entry.get("mode") in ("100644", "100755")
                   for path, entry in entries.items())

    selector_context = {
        "before_hcs_present": has_hcs_file(before_tree),
        "after_hcs_present": has_hcs_file(after_tree),
    }
    # Derive complete changed-path inventory from pinned trees, avoiding the
    # compare API's 300-file cap. Rename hints may be incomplete at that cap.
    hints = {f["filename"]: f for f in files}
    changed = sorted(path for path in before_tree.keys() | after_tree.keys()
                     if before_tree.get(path) != after_tree.get(path)
                     and any(entries.get(path, {}).get("type") in ("blob", "commit")
                             for entries in (before_tree, after_tree)))
    renamed_from = {f["previous_filename"] for f in files
                    if f["status"] == "renamed" and f.get("previous_filename")}
    inventory = []
    for path in changed:
        if path in renamed_from and path not in after_tree:
            continue
        hint = hints.get(path, {})
        old_path = hint.get("previous_filename") if hint.get("status") == "renamed" else path
        if old_path not in before_tree:
            old_path = None
        new_path = path if path in after_tree else None
        inventory.append({"before_path": old_path, "after_path": new_path,
                          "status": "renamed" if old_path and old_path != path else
                          "modified" if old_path and new_path else "added" if new_path else "removed",
                          "sources": [], "omissions": [], "configuration_evidence": []})
    pack = {
        "schema": SCHEMA, "policy": POLICY, "collector_version": __version__,
        "stage": "evidence_collected",
        "intake_mode": "historical_read_only" if historical else "live",
        "publication_allowed": not historical,
        "delivery_mode": "preview", "repository": repo, "pr": number,
        "authenticated_account": account, **pr, "merge_base_sha": merge_base,
        "collected_at": utc_now(), "correlation_id": str(uuid4()),
        # Account for final metadata before selecting source/check records.
        # Fixed-width placeholders are replaced without growing the JSON pack.
        "rechecked_at": utc_now(), "evidence_digest": "0" * 64,
        "tracking_status": "not_started", "files": inventory,
        "selector_context": selector_context,
        "scope": {"inventory": "complete_pinned_tree_comparison",
                  "source": "whole_selected_files_and_bounded_changed_and_configuration_excerpts",
                  "rename_hints": "possibly_incomplete" if len(files) >= 300 else "compare_api",
                  "surrounding_files": "bounded_hypercode_and_one_hop_literal_references",
                  "context_inventory_limited": False,
                  "declarative_evidence_limited": False,
                  "pr_authored_text": "not_collected",
                  "behavior": "not_executed", "secret_detection": "known_patterns_and_path_filters_not_a_content_guarantee",
                  "commit_status_contexts": "not_collected"},
        "limits": {"source_files": MAX_FILES, "evidence_bytes": MAX_BYTES,
                   "deadline_seconds": DEADLINE_SECONDS, "context_files": MAX_CONTEXT_FILES,
                   "context_bytes": MAX_CONTEXT_BYTES, "prose_bytes": MAX_PROSE_BYTES},
        "checks": [], "check_omissions": [],
    }
    if len(encoded(pack)) + 128 > MAX_BYTES:
        raise EvidenceLimitError("Changed-file inventory exceeds the evidence limit")
    _admit_context(pack, _architecture_context(inventory, before_tree, after_tree))
    selected = 0
    source_records_count = 0
    configuration_bytes_used = 0
    context_bytes_used = 0
    prose_bytes_used = 0

    def collect_items(items):
        nonlocal selected, source_records_count, configuration_bytes_used
        nonlocal context_bytes_used, prose_bytes_used
        ordered = sorted(items, key=file_priority)
        for index, item in enumerate(ordered):
            paths = [p for p in (item["before_path"], item["after_path"]) if p is not None]
            reason = next((_source_exclusion(p) for p in paths if _source_exclusion(p)), None)
            if reason or selected >= MAX_FILES:
                item["omissions"].append({"side": "both", "reason": reason or "source_file_limit"})
                continue
            path = item["after_path"]
            old_entry = before_tree.get(item["before_path"], {})
            new_entry = after_tree.get(path, {})
            available = max(0, MAX_BYTES - len(encoded(pack)) - 1024)
            sizes = [entry.get("size") for entry in (old_entry, new_entry)]
            if (item["status"] == "modified" and path == item["before_path"]
                    and all(type(size) is int and size >= 0 for size in sizes)
                    and sum(sizes) > available):
                pairs = _changed_windows(api, repo, merge_base, pr["head_sha"], item,
                                         before_tree, after_tree)
                used = 0
                for pair in pairs:
                    if source_records_count + 2 > configuration_evidence.MAX_SOURCE_RECORDS:
                        break
                    pair_size = sum(len(encoded(record)) for record in pair)
                    if used + pair_size > min(32768, available):
                        continue
                    item["sources"].extend(pair)
                    item["omissions"].append({"side": "both", "reason": "changed_source_excerpted"})
                    if len(encoded(pack)) + 1024 > MAX_BYTES:
                        del item["sources"][-2:]
                        item["omissions"].pop()
                        break
                    item["omissions"].pop()
                    source_records_count += 2
                    used += pair_size
                if used:
                    item["omissions"].append({"side": "both", "reason": "changed_source_excerpted"})
                    selected += 1
                    continue
            if item.get("status") != "context" and len(paths) == 2 and all(
                    path.endswith(".md") for path in paths):
                pair_sizes = [entries.get(item[f"{side}_path"], {}).get("size")
                              for side, entries in (("before", before_tree), ("after", after_tree))]
                if all(type(size) is int and size >= 0 for size in pair_sizes) and sum(
                        pair_sizes) > min(MAX_PROSE_BYTES - prose_bytes_used,
                                          max(0, MAX_BYTES - len(encoded(pack)) - 1024)):
                    # Avoid spending the remaining budget on a before-only
                    # document that normalization cannot use as a comparison.
                    item["omissions"].append({"side": "both", "reason": "input_byte_limit"})
                    continue
            included = False
            present_sides = [("before", merge_base, before_tree), ("after", pr["head_sha"], after_tree)]
            for side, revision, entries in present_sides:
                path = item[f"{side}_path"]
                if path is None:
                    continue  # Expected absence for an addition/removal, not a read failure.
                is_configuration = configuration_evidence.accepts_path(path, exclusion(path))
                budget = MAX_BYTES - len(encoded(pack)) - 1024
                if is_configuration:
                    budget = min(configuration_evidence.MAX_FILE_BYTES, MAX_BYTES)
                if item["status"] == "context":
                    budget = configuration_evidence.MAX_FILE_BYTES
                if path.endswith(".md"):
                    budget = min(budget, MAX_PROSE_BYTES - prose_bytes_used)
                record, reason = source(api, repo, revision, path, entries, max(0, budget))
                if record is not None:
                    record["side"] = side
                    remaining_sides = sum(item[f"{value}_path"] is not None
                                          for value in (("before", "after") if side == "before" else ("after",)))
                    remaining_files = sum(value["status"] == "context" for value in ordered[index:])
                    context_budget = (max(0, MAX_CONTEXT_BYTES - context_bytes_used)
                                      // max(1, remaining_files) // max(1, remaining_sides))
                    if item["status"] == "context" and not is_configuration:
                        if configuration_evidence.contains_sensitive_content(record["content"]):
                            item["omissions"].append({"side": side, "reason": "secret_pattern"})
                            continue
                        record, context_reason = _context_excerpt(record, inventory, context_budget)
                        if context_reason:
                            item["omissions"].append({"side": side, "reason": context_reason})
                        if record is None:
                            continue
                    if is_configuration:
                        remaining_total = max(0, configuration_evidence.MAX_TOTAL_BYTES -
                                              configuration_bytes_used)
                        if item["status"] == "context":
                            remaining_total = min(remaining_total, context_budget)
                        source_slots = max(0, configuration_evidence.MAX_SOURCE_RECORDS -
                                           source_records_count)
                        sides_present = sum(item[f"{candidate_side}_path"] is not None
                                            for candidate_side in ("before", "after"))
                        per_side_limit = source_slots // max(1, sides_present)
                        excerpts, coverage = configuration_evidence.extract(
                            path, record, max_total_bytes=remaining_total,
                            max_excerpts=per_side_limit)
                        coverage.update(side=side, path=path, revision=revision)
                        item["configuration_evidence"].append(coverage)
                        # The full source is deliberately discarded after this
                        # point; only excerpts and their coverage record enter
                        # the evidence pack. Check encoded size after adding the
                        # coverage metadata and after every excerpt.
                        if len(encoded(pack)) + 1024 > MAX_BYTES:
                            item["configuration_evidence"].pop()
                            item["omissions"].append({"side": side,
                                                      "reason": "encoded_evidence_byte_limit"})
                            reason = "encoded_evidence_byte_limit"
                            excerpts = []
                        accepted_ids = []
                        for excerpt in excerpts:
                            item["sources"].append(excerpt)
                            source_records_count += 1
                            if len(encoded(pack)) + 1024 > MAX_BYTES:
                                item["sources"].pop()
                                source_records_count -= 1
                                coverage["omissions"].append({
                                    "line_start": excerpt["line_start"],
                                    "line_end": excerpt["line_end"],
                                    "reason": "encoded_evidence_byte_limit",
                                })
                                coverage["coverage"] = "partial"
                                continue
                            accepted_ids.append(configuration_evidence.source_id(
                                excerpt["revision"], excerpt["path"], excerpt["content_sha256"]))
                            configuration_bytes_used += excerpt["content_bytes"]
                            if item["status"] == "context":
                                context_bytes_used += excerpt["content_bytes"]
                        if coverage in item["configuration_evidence"]:
                            coverage["excerpt_source_ids"] = accepted_ids
                        if not accepted_ids:
                            item["omissions"].append({"side": side,
                                                      "reason": (coverage.get("omissions") or [{}])[0].get(
                                                          "reason", "configuration_excerpt_limit")})
                        included = included or bool(accepted_ids)
                    else:
                        if source_records_count >= configuration_evidence.MAX_SOURCE_RECORDS:
                            reason = "source_file_limit"
                            item["omissions"].append({"side": side, "reason": reason})
                            continue
                        item["sources"].append(record)
                        source_records_count += 1
                        if len(encoded(pack)) + 1024 > MAX_BYTES:
                            item["sources"].pop()
                            source_records_count -= 1
                            reason = "encoded_evidence_byte_limit"
                        else:
                            included = True
                            if item["status"] == "context":
                                context_bytes_used += record["content_bytes"]
                            if path.endswith(".md"):
                                prose_bytes_used += record["content_bytes"]
                if reason:
                    item["omissions"].append({"side": side, "reason": reason})
            if included:
                selected += 1

    collect_items(inventory)
    context = _admit_context(pack, _referenced_context(inventory, before_tree, after_tree))
    collect_items(context)
    if declarative_grants:
        from .declarative_intake import collect_facts
        records = collect_facts(api, repo, number, merge_base, pr["head_sha"], before_tree,
                                after_tree, inventory, declarative_grants)
        if records:
            pack["declarative_evidence"] = []
            for record in records:
                pack["declarative_evidence"].append(record)
                if len(encoded(pack)) + 128 > MAX_BYTES and record["facts"]:
                    record.update(status="omitted", reason="encoded_evidence_byte_limit",
                                  git_blob_sha=None, content_sha256=None, facts=[])
                if len(encoded(pack)) + 128 > MAX_BYTES:
                    pack["declarative_evidence"].pop()
                    pack["scope"]["declarative_evidence_limited"] = True
            if not pack["declarative_evidence"]:
                del pack["declarative_evidence"]
    try:
        checks = api.get(f"repos/{repo}/commits/{pr['head_sha']}/check-runs?per_page=100",
                         "{total_count,check_runs:[.check_runs[]|{id,name,status,conclusion,head_sha}]}")
        observed_at = utc_now()
        for check in checks["check_runs"]:
            if check.get("head_sha") != pr["head_sha"]:
                pack["check_omissions"].append("revision_mismatch")
                continue
            record = {**check, "retrieved_at": observed_at, "method": "github_check_runs_api"}
            pack["checks"].append(record)
            if len(encoded(pack)) + 128 > MAX_BYTES:
                pack["checks"].pop()
                pack["check_omissions"].append("evidence_byte_limit")
                break
        if checks["total_count"] > len(checks["check_runs"]):
            pack["check_omissions"].append("check_api_page_limit")
    except IntakeError:
        pack["check_omissions"].append("check_read_failure")
    current = metadata(api, repo, number)
    check_eligibility(repo, number, current, account)
    stable_fields = ("base_sha", "head_sha", "merged_at", "merge_commit_sha") if historical else (
        "base_sha", "head_sha", "state", "draft")
    if any(current.get(field) != pr.get(field) for field in stable_fields):
        raise IntakeError("PR revisions changed during collection; rerun intake")
    pack["rechecked_at"] = utc_now()
    _bound_evidence(pack)
    pack["evidence_digest"] = digest({key: value for key, value in pack.items()
                                      if key != "evidence_digest"})
    if len(encoded(pack)) > MAX_BYTES:
        raise EvidenceLimitError("Evidence pack exceeds the byte limit")
    return pack


def collect(repo, number, api=None, *, declarative_grants=None):
    """Collect a preview for a currently open eligible PR."""
    return _collect(repo, number, api, historical=False, declarative_grants=declarative_grants)


def collect_historical(repo, number, api=None, *, declarative_grants=None):
    """Collect a merged PR as a historical read-only sample."""
    return _collect(repo, number, api, historical=True, declarative_grants=declarative_grants)


def preview(pack):
    mode = pack.get("intake_mode", "live")
    historical = mode == "historical_read_only"
    rows = ["# HyperReview evidence preview", "", "Stage: **evidence_collected**.", "",
            *( ["Mode: **historical read-only**. Publication is disabled for this evidence.", ""]
               if historical else [] ),
            "Architecture inference, Hypercode projections, and MLflow tracking have not started.", "",
            f"PR: https://github.com/{pack['repository']}/pull/{pack['pr']}", "",
            f"Base: `{pack['base_sha']}`", f"Merge base: `{pack['merge_base_sha']}`",
            f"Head: `{pack['head_sha']}`", f"Evidence digest: `{pack['evidence_digest']}`", "",
            "Selector context from complete pinned trees: "
            f"before .hcs={pack['selector_context']['before_hcs_present']}, "
            f"after .hcs={pack['selector_context']['after_hcs_present']}.", "",
            "Source scope: selected changed files only. No program was executed.",
            "Path filtering does not guarantee that source content contains no secrets.", "",
            "## Changed-file inventory", "", "```text"]
    for item in pack["files"]:
        path = item["after_path"] or item["before_path"]
        reasons = ", ".join(o["reason"] for o in item["omissions"]) or "none"
        # JSON encoding keeps control characters/backticks from closing the fence.
        rows.append(json.dumps({"path": path, "status": item["status"],
                                "included_sides": len(item["sources"]), "omissions": reasons}))
    rows += ["```"]
    if pack["scope"].get("declarative_evidence_limited", False):
        rows += ["", "Some operator-granted declarative evidence was omitted due to the evidence byte limit."]
    if pack.get("declarative_evidence"):
        rows += ["", "## Operator-granted declarative evidence", "",
                 "Declarations from verified blobs; not observed behavior or verified references.",
                 "Eligible facts can be passed to a model request subject to its selection and size limits.", "", "```json"]
        rows.extend(json.dumps(item, sort_keys=True) for item in pack["declarative_evidence"])
        rows.append("```")
    rows += ["", f"Check-run observations: {len(pack['checks'])} (head revision only).",
             "Commit-status contexts and surrounding files were not collected.",
             f"Check omissions: {html.escape(', '.join(pack['check_omissions']) or 'none')}.",
             "", "A passing check establishes only its own reported result."]
    return "\n".join(rows) + "\n"


def save(pack, root):
    # Operator chooses the destination. No path from source/model data is used.
    root = Path(os.path.abspath(root))
    for parent in (*reversed(root.parents), root):
        if parent.is_symlink():
            raise IntakeError("Output root must not traverse symlinks")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    destination = root / str(uuid4())
    destination.mkdir(mode=0o700)
    try:
        for name, body in (("evidence.json", encoded(pack)), ("preview.md", preview(pack).encode())):
            fd = os.open(destination / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as file:
                file.write(body)
    except Exception:
        for name in ("evidence.json", "preview.md"):
            (destination / name).unlink(missing_ok=True)
        destination.rmdir()
        raise
    return destination
