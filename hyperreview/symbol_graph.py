"""Read owner-pinned Swift Symbol Graphs, optionally scoped by address reports."""

from dataclasses import dataclass
import re
from urllib.parse import unquote, urlsplit

from . import intake
from .feedback import _parse_json_bytes
from .measurements import count, hex_id, label, private_input, require, sha, source_path
from .symbol_matching import Pair, Scope, match


@dataclass(frozen=True, slots=True)
class Snapshot:
    scope: Scope
    symbols: dict
    selection: dict | None = None
    lens: tuple | None = None
    fixture: str | None = None


def _read(path, pin, limit):
    require(hex_id(pin))
    raw = private_input(path, limit)
    require(sha(raw) == pin, "symbol_digest_mismatch")
    data = _parse_json_bytes(raw.decode("utf-8"))
    require(type(data) is dict)
    return data


def _text(value, limit=512):
    require(type(value) is str and 0 < len(value) <= limit and value.isprintable()
            and value == value.strip())
    return value


def _scope(graph, profile):
    metadata, module = graph["metadata"], graph["module"]
    platform, version = module["platform"], metadata["formatVersion"]
    require(label(module["name"]) and label(profile))
    for field in ("major", "minor", "patch"):
        count(version[field])
    _text(platform["architecture"])
    _text(platform["operatingSystem"]["name"])
    return Scope(module["name"], "swift", _text(metadata["generator"]),
                 intake.digest(platform), intake.digest(version), profile)


def _index(graph):
    entries = graph["symbols"]
    require(type(entries) is list and 0 < len(entries) <= 20000)
    symbols, paths = {}, {}
    for entry in entries:
        identifier, kind = entry["identifier"], entry["kind"]["identifier"]
        key = _text(identifier["precise"], 2048)
        require(identifier["interfaceLanguage"] == "swift" and key.startswith("s:")
                and len(key) > 2 and not any(c.isspace() for c in key))
        require(key not in symbols, "duplicate_symbol")
        parts = entry["pathComponents"]
        require(type(parts) is list and parts and label(kind) and kind.startswith("swift."))
        symbol = {"name": _text(".".join(_text(p) for p in parts)), "kind": kind}
        if "location" in entry:
            loc = entry["location"]
            uri = urlsplit(_text(loc["uri"], 4096))
            if uri.scheme == "file" and not uri.netloc and not uri.query and not uri.fragment:
                path = unquote(uri.path, errors="strict")
                require(path.startswith("/") and not {".", ".."}.intersection(path.split("/")))
                paths[key] = path
                symbol["line"] = count(loc["position"]["line"]) + 1
                filename = path.rsplit("/", 1)[-1]
                if source_path(filename):
                    symbol["file"] = filename
        symbols[key] = symbol
    return symbols, paths


def _selection(report, scope, side, symbols, paths):
    require(report["module"] == scope.module and report["graphTool"] == scope.generator
            and report["graphDigest"] == "sha256:" + side["graph_sha256"]
            and report["admission"] == "not_evaluated", "unbound_selection")
    require(hex_id(report["fixtureRevision"], 40))
    criterion, binding = report["criterion"]["id"], report["binding"]
    require(label(criterion) and label(binding))
    addresses = report["addresses"]
    require(type(addresses) is list and 0 < len(addresses) <= 256)
    selected = {}
    for address in addresses:
        key, path = address["precise"], address["path"]
        require(key not in selected and key in paths and source_path(path)
                and paths[key].endswith("/" + path)
                and symbols[key]["line"] == count(address["line"], 1)
                and symbols[key]["kind"] == address["kind"]
                and symbols[key]["name"] == address["symbol"], "invalid_symbol_address")
        selected[key] = {"role": _text(address["role"], 96), "basis": _text(address["basis"]),
                         "path": path}
    definition = _text(report["criterion"]["text"], 2048)
    return Snapshot(scope, symbols, selected, (criterion, binding, intake.digest(definition)),
                    report["fixtureRevision"])


def _load(directory, name, side):
    fields = {"revision", "variant", "profile", "graph_sha256"}
    require(set(side) in (fields, fields | {"selection_sha256"}))
    require(hex_id(side["revision"], 40) and label(side["variant"]))
    graph = _read(directory / f"{name}.symbols.json", side["graph_sha256"], 16 * 1024**2)
    scope = _scope(graph, side["profile"])
    symbols, paths = _index(graph)
    if "selection_sha256" not in side:
        return Snapshot(scope, symbols)
    report = _read(directory / f"{name}.selection.json", side["selection_sha256"], 256 * 1024)
    return _selection(report, scope, side, symbols, paths)


def compare(path, pin, base, head):
    manifest = _read(path, pin, 8192)
    require(set(manifest) == {"schema", "repository", "before", "after"}
            and manifest["schema"] == "hyperreview.symbol_pair.v1"
            and re.fullmatch(r"[A-Za-z0-9_-]{1,100}/[A-Za-z0-9_-][A-Za-z0-9_.-]{0,99}",
                             manifest["repository"]))
    before, after = manifest["before"], manifest["after"]
    left = _load(path.parent, "before", before)
    right = _load(path.parent, "after", after)
    require(left.lens == right.lens, "different_selections")
    pair = Pair(left.scope, right.scope, before["revision"], after["revision"], base, head)
    result = match(pair, left.symbols, right.symbols, left.selection, right.selection)
    result.update(schema="hyperreview.symbol_comparison.v1", manifest_sha256=pin,
                  repository=manifest["repository"], before=before, after=after,
                  module=left.scope.module, generator=left.scope.generator, revision_source="operator_manifest",
                  comparison="revision" if before["variant"] == after["variant"] else "variant")
    if left.lens:
        criterion, binding, definition_digest = left.lens
        result.update(criterion=criterion, binding=binding, criterion_digest=definition_digest,
                      fixture_before=left.fixture, fixture_after=right.fixture)
    return result


def _unpaired(rows, side, other):
    names = []
    other_names = {row[other]["name"] for row in rows
                   if row["selection_" + other] and not row["selection_" + side]}
    for row in rows:
        if row["selection_" + side] is None or row["selection_" + other] is not None:
            continue
        symbol = row[side]
        name = symbol["name"]
        note = ""
        if row[other] is not None:
            note = " (есть в обоих графах)"
        elif name in other_names:
            note = " (то же имя, другой ID)"
        if not re.fullmatch(r"[A-Za-z0-9_.():]{1,100}", name):
            name = "SHA-256 " + sha(row["precise"].encode())[:12]
        filename = row["selection_" + side]["path"].rsplit("/", 1)[-1]
        names.append(f"`{name}` · `{filename}:{symbol['line']}`{note}")
    return ", ".join(names[:6] + (["…"] if len(names) > 6 else []))


def render(result):
    before, after = result["before"], result["after"]
    title = "Сравнение вариантов" if result["comparison"] == "variant" else "Сравнение ревизий"
    lines = [f"**{title} · `{result['module']}`**", "",
             f"`{before['revision'][:12]}` (`{before['variant']}`) → "
             f"`{after['revision'][:12]}` (`{after['variant']}`)", "",
             "| Область | До | После | Общих ID | Только до | Только после |",
             "|---|---:|---:|---:|---:|---:|"]
    for field, title in (("module_counts", "Модуль"), ("selection_counts", result.get("criterion"))):
        if field in result:
            counts = result[field]
            lines.append(f"| `{title}` | {counts['before']} | {counts['after']} | {counts['matched']} "
                         f"| {counts['before_only']} | {counts['after_only']} |")
    if "selection_counts" in result:
        for side, other, title in (("before", "after", "до"), ("after", "before", "после")):
            names = _unpaired(result["symbols"], side, other)
            if names:
                lines += ["", f"Только в выборке {title} — {names}."]
    lines += ["", "Ревизии указаны оператором. Совпадение ID не подтверждает вызов или поведение."]
    return "\n".join(lines) + "\n"
