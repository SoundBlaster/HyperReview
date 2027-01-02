"""Reproject a pinned local BDD sidecar. Catalog paths are data, never file inputs."""

from dataclasses import dataclass
import re

from specification_core import PredicateSpec

from .criterion_binding import valid_address
from .feedback import _parse_json_bytes
from .intake import encoded
from .measurements import count, hex_id, label, private_input, require, sha, source_path
from .outcome_history import History, LIMIT, V2


STATUSES = ("idea", "stub", "outlined", "specified", "linked", "reviewed", "frozen")
GATES = ("none", "review_pending", "blocked", "split_required", "redirected", "escalated")


def _catalog_pins(catalog, history, inputs):
    data = history.data
    fields = ("schemaVersion namespace nodeID nodePath nodeDigest status gate passportID passportPath "
              "passportDigest criterion criterionPointer binding probe profile host member planPath "
              "planDigest mapDigest bindingsDigest contractsDigest scenarios")
    require(type(catalog) is dict and catalog.keys() == set(fields.split()), "invalid_bdd_catalog")
    require(count(catalog["schemaVersion"]) == 1 and catalog["status"] in STATUSES and catalog["gate"] in GATES
            and all(label(catalog[key]) for key in ("profile", "binding", "probe"))
            and all(type(catalog[key]) is str and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,95}", catalog[key])
                    for key in ("namespace", "host", "member")), "invalid_bdd_policy")
    focus = data["focus"]["criterion"]
    pointer = next(c.pointer for c in history.criteria if c.criterion == focus)
    require(catalog["nodeID"] == data["node"] and catalog["passportID"] == data["passport_id"]
            and catalog["criterion"] == focus and catalog["criterionPointer"] == pointer, "foreign_bdd_catalog")
    pins = data["provenance"]
    require(catalog["nodeDigest"] == "sha256:" + pins["node_sha256"]
            and catalog["passportDigest"] == "sha256:" + pins["passport_sha256"], "stale_bdd_catalog")

    # planDigest identifies the measured source file. provenance.plan_sha256 pins the actual run plan.
    measured = {catalog[k + "Path"]: catalog[k + "Digest"] for k in ("node", "passport", "plan")}
    require(len(measured) == 3 and type(inputs) is dict and len(inputs) == 3
            and all(source_path(p) and type(v) is str and re.fullmatch(r"sha256:[a-f0-9]{64}", v)
                    for p, v in (*measured.items(), *inputs.items())), "invalid_bdd_sources")
    # Projection v1 supplies the catalog source pins by path; use only their declared roles, never open them.
    filenames = {"scenarios.json": "mapDigest", "bindings.json": "bindingsDigest", "contracts.json": "contractsDigest"}
    require({path.rsplit("/", 1)[-1]: digest for path, digest in inputs.items()} ==
            {name: catalog[field] for name, field in filenames.items()}
            and measured.keys().isdisjoint(inputs), "foreign_bdd_sources")
    return measured


def _observations(events):
    for event in events:
        for obligation in event["obligations"]:
            for attempt in obligation["attempts"]:
                yield dict(activation=event["id"], sequence=event["sequence"], build=event["build"],
                           criterion=obligation["criterion"], attempt=attempt["id"],
                           **{k: attempt[k] for k in ("scenario_id", "operation", "journal_sha256", "outcome", "effect")})


def _declarations(catalog, history, cases):
    rows = catalog["scenarios"]
    require(type(rows) is list and 1 <= len(rows) <= 128, "invalid_bdd_inventory")
    inventory = {c.criterion for c in history.criteria}
    ids, keys = set(), set()
    for row in rows:
        require(type(row) is dict and row.keys() == {"id", "key", "acceptance", "criteria", "cases", "title", "steps"})
        name, key = row["id"], row["key"]
        require(label(name) and name not in ids and type(key) is str and key not in keys
                and re.fullmatch(re.escape(catalog["namespace"]) + r"\.scenarios\.[A-Za-z_][A-Za-z0-9_]{0,95}", key)
                and key.rsplit(".", 1)[1] != "all", "invalid_bdd_identity")
        ids.add(name)
        keys.add(key)
        require(valid_address(history.data["provenance"]["commit"], history.data["node"], row["acceptance"])
                and type(row["steps"]) is list and row["steps"]
                and all(type(s) is str and s.strip() for s in (row["title"], *row["steps"])),
                "invalid_bdd_declaration")
        criteria, codes = row["criteria"], row["cases"]
        require(type(criteria) is list and criteria and criteria[0] == catalog["criterion"]
                and all(label(c) and c in inventory for c in criteria) and len(criteria) == len(set(criteria))
                and type(codes) is list and all(type(code) is str and code in cases
                and cases[code]["criterion"] in criteria for code in codes)
                and len(codes) == len(set(codes)), "invalid_bdd_binding")
        yield dict(id=name, key=key, acceptance=row["acceptance"], criteria=criteria, cases=codes,
                   observations=[cases[code] for code in codes])


def _projection(history, catalog, digest, inputs):
    data = history.data
    measured = _catalog_pins(catalog, history, inputs)
    attempts = list(_observations(data["activations"]))
    cases = {row["scenario_id"]: row for row in attempts}
    require(len(cases) == len(attempts), "ambiguous_bdd_case")
    rows = list(_declarations(catalog, history, cases))
    mapped = {code for row in rows for code in row["cases"]}
    observed = {a["criterion"] for a in attempts}
    return dict(schema="speclink.outcome_scenarios.v1", bdd_verdict="not_evaluated",
                measured_inputs=measured, catalog_inputs=inputs, catalog_sha256=digest,
                history_sha256=history.digest, node_path=catalog["nodePath"], scenarios=rows,
                attempt_count=len(attempts), unmapped=[a for a in attempts if a["scenario_id"] not in mapped],
                unobserved_criteria=[c.criterion for c in history.criteria if c.criterion not in observed],
                **{k: data[k] for k in ("provenance", "node", "passport_id", "criteria", "scope", "trust", "admission")})


@dataclass(frozen=True, slots=True)
class Projection:
    report: dict
    declaration_hashes: dict[str, str]
    catalog_inputs: dict[str, str]
    ordered_steps: dict[str, tuple[str, ...]]


def load(history: History, scenarios, pin, catalog, *, validate_catalog=None):
    require(history.data["schema"] == V2 and hex_id(pin), "bdd_requires_pinned_v2")
    raw = private_input(scenarios, LIMIT)
    require(sha(raw) == pin, "scenarios_digest_mismatch")
    sidecar = _parse_json_bytes(raw.decode("utf-8"))
    require(type(sidecar) is dict and sidecar["history_sha256"] == history.digest, "foreign_bdd_history")
    source = private_input(catalog, LIMIT)
    digest = sha(source)
    require(sidecar["catalog_sha256"] == digest, "catalog_digest_mismatch")
    catalog = _parse_json_bytes(source.decode("utf-8"))
    expected = _projection(history, catalog, digest, sidecar["catalog_inputs"])
    # Exact keys, order and JSON types, including false vs 0 and true vs 1.
    require(encoded(sidecar) == encoded(expected), "inconsistent_bdd_projection")
    if validate_catalog is not None:
        validate_catalog(catalog, sidecar["catalog_inputs"])
    scenarios = [dict(id=row["id"], acceptance=row["acceptance"], criteria=row["criteria"], cases=row["cases"],
                      attempts=[a["attempt"] for a in row["observations"]]) for row in expected["scenarios"]]
    report = dict(scenarios_sha256=pin, catalog_sha256=digest, scenarios=scenarios,
                  node_status=catalog["status"], gate=catalog["gate"],
                  attempt_count=expected["attempt_count"], unmapped=[a["attempt"] for a in expected["unmapped"]],
                  unobserved_criteria=expected["unobserved_criteria"])
    declarations = {r["id"]: sha(encoded([r["title"], r["steps"]])) for r in catalog["scenarios"]}
    steps = {row["id"]: tuple(sha(encoded(step)) for step in row["steps"]) for row in catalog["scenarios"]}
    return Projection(report, declarations, expected["catalog_inputs"], steps)


def attach(side, projection):
    side["bdd"] = projection
    by_attempt = {}
    for row in projection["scenarios"]:
        for attempt in row["attempts"]:
            by_attempt.setdefault(attempt, []).append(dict(id=row["id"], acceptance=row["acceptance"]))
    for case in side["timeline"]:
        case["bdd"] = sorted(by_attempt.get(case["attempt"], []), key=lambda pair: pair["id"])


@dataclass(frozen=True, slots=True)
class BindingPair:
    base: tuple
    head: tuple


MATCHING_BDD = PredicateSpec[BindingPair](
    lambda pair: bool(pair.base) and pair.base == pair.head, name="measurement_matching_bdd",
)


def differences(base, head, projections):
    if base["node"] == head["node"] and base["provenance"]["node_sha256"] == head["provenance"]["node_sha256"]:
        require(all(base["bdd"][k] == head["bdd"][k] for k in ("node_status", "gate")), "contradictory_bdd_policy")
        old, new = (p.declaration_hashes for p in projections)
        require(all(old[k] == new[k] for k in old.keys() & new.keys()), "contradictory_bdd_declaration")
    reasons = set()
    for left, right in zip(base["timeline"], head["timeline"]):
        pair = BindingPair(tuple(left["bdd"]), tuple(right["bdd"]))
        if not MATCHING_BDD.is_satisfied_by(pair):
            reasons.add("bdd_mismatch" if pair.base and pair.head else "bdd_missing")
    return sorted(reasons)
