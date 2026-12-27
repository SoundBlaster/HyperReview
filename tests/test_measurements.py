import base64
from dataclasses import asdict, replace
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from hyperreview import intake, speclink, specification_metrics as metrics
from hyperreview.feedback import FeedbackError
from hyperreview.measurements import (EXPERIMENT, MeasurementError, Projection, Review,
                                      private_input, read_projection, render_suffix, sha)
from test_feedback import make_bundle
from test_model_contract import BASE, HEAD, REPO, pack, source


def projection():
    review = Review(REPO, 42, BASE, BASE, HEAD, "1"*64, "2"*64, "3"*64)
    sources = tuple(dict(source(side, "def check():\n    pass\n"), id=side)
                    for side in ("before", "after"))
    node = {"before_refs": ["before"], "after_refs": ["after"], "architecture_id": "#policy",
            "before_role": "Policy", "after_role": "Policy"}
    return Projection(review, sources, (node,))


def reports():
    def point(value):
        return {"path": "src/app.py", "line": 1, "value": value, "name": "check"}
    common = dict(project=REPO, schema_version=1, contract_digest="f"*64, status="provisional")
    result = {"provenance": dict(schema_version=1, repository=REPO, pr_number=42, base_sha=BASE,
                                 head_sha=HEAD, analyzer_sha="e"*40, trusted_workflow_sha=BASE,
                                 collection_run_id="10", collection_attempt="1", upstream_ci_run_id="9")}
    for side, revision, value in (("before", BASE, 1), ("after", HEAD, 2)):
        complexity = dict(status="complete", versions={"radon": "6.0.1"},
                          summary=dict(cc_sum=value, cog_sum=1, sloc=12),
                          files={"src/app.py": {"cyclomatic": [dict(name="check", cc=value, line=1)]}})
        result[side] = dict(common, primary=dict(
            schema_version=1, counting_rule_version=12, source_revision=revision,
            source_digest=revision[0]*64, specification_definitions=value, remaining_opportunities=7,
            provisional=True, unknown_specifications=1), supplementary={"python_complexity": complexity},
            opportunity_sites=dict(version=1, verified_paths=["src/app.py"], repo_prefix=""))
    row = dict(before=point(1), after=point(2), metric="CC", delta=1,
               correspondence="same_path_and_unique_reported_name")
    result["diff"] = dict(common, before_source_digest="a"*64, after_source_digest="b"*64,
                          function_changes=dict(status="provisional", version=1, rows=[row]),
                          supplementary={"python_complexity": dict(status="comparable", delta=dict(
                              cc_sum=1.0, cog_sum=0.0, sloc=0.0))},
                          primary=dict(unknown_specifications_delta=0,
                                       specification_definitions=dict(before=1, after=2, delta=1),
                                       remaining_opportunities=dict(before=7, after=7, delta=0)))
    return result


def archive(reports, extra=None):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as output:
        for key, value in reports.items():
            output.writestr(key + ".json", intake.encoded(value))
        output.writestr("scope-manifest.toml", b"")
        output.writestr("collection-config.toml", b"")
        if extra:
            output.writestr(extra, b"")
    return stream.getvalue()


def collect(data=None, target=None):
    raw = archive(data or reports())
    return metrics.collect(target or projection(), raw, sha(raw))


class StaticTests(unittest.TestCase):
    def test_replay_preserves_bytes_and_omits_ambiguous_node(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp).resolve() / "review"
            evidence = pack([source(side, "def check():\n    pass\n") for side in ("before", "after")],
                            base_sha=BASE)
            *_, raw = make_bundle(bundle, evidence)
            target = read_projection(bundle, sha(raw))
            record = collect(target=target)
            suffix = render_suffix(target.review, [record])
            self.assertIn("provisional", suffix)
            self.assertIn("U 0", suffix)
            self.assertNotIn("клонов", suffix)
            self.assertNotIn("check", suffix)
            self.assertEqual((bundle / "preview-compact.md").read_bytes(), raw)
            link = Path(tmp).resolve() / "symlink"
            link.symlink_to(bundle / "preview-compact.md")
            from hyperreview.worker import WorkerError
            with self.assertRaises(WorkerError):
                private_input(link, 100000)

    def test_project_and_function_deltas_are_distinct(self):
        record = collect()
        suffix = render_suffix(projection().review, [record])
        self.assertIn("`Policy`", suffix)
        self.assertIn(HEAD + "/src/app.py#L1", suffix)
        self.assertIn("CC 1 → 2", suffix)
        self.assertIn("Σ CC +1", suffix)
        self.assertIn("не установлено · 1 → 1", suffix)
        self.assertNotIn("radon", suffix)
        for key in ("pr", "base_sha", "merge_base_sha", "head_sha", "preview_sha256"):
            changed = replace(projection().review, **{key: 43 if key == "pr" else
                              "9" * (64 if key == "preview_sha256" else 40)})
            with self.assertRaises(MeasurementError):
                render_suffix(changed, [record])

    def test_repeated_role_needs_a_visible_selector(self):
        p = projection()
        other = dict(p.nodes[0], after_refs=["other"], before_refs=[], before_role=None,
                     architecture_id="#second")
        repeated = replace(p, nodes=(*p.nodes, other), after_hc="App\n  Policy\n  Policy\n")
        self.assertEqual(collect(target=repeated)["values"]["functions"], [])
        visible = replace(repeated, after_hc="App\n  Policy#policy\n  Policy#second\n")
        self.assertIn("Policy#policy", render_suffix(p.review, [collect(target=visible)]))
        self.assertNotIn("#policy", render_suffix(p.review, [collect(target=p)]))

    def test_wrong_revision_digest_contract_and_arithmetic_never_bind(self):
        target = projection()
        with self.assertRaises(MeasurementError):
            collect(target=replace(target, review=replace(target.review, merge_base_sha="e"*40)))
        for path, value in (("provenance.repository", "foreign/project"), ("provenance.pr_number", 11),
                            ("after.primary.source_revision", BASE), ("before.primary.source_digest", "3"*64),
                            ("before.contract_digest", "4"*64), ("after.primary.counting_rule_version", 11),
                            ("diff.primary.specification_definitions.delta", 22),
                            ("diff.supplementary.python_complexity.delta.sloc", True),
                            ("after.supplementary.python_complexity.versions.radon", "0")):
            data = reports()
            item = data
            *keys, key = path.split(".")
            for part in keys:
                item = item[part]
            item[key] = value
            with self.subTest(path=path), self.assertRaises(MeasurementError):
                collect(data)
        for raw in (b"not an archive", archive(reports(), "../outside"), b"a"*(metrics.ARCHIVE_LIMIT+1)):
            with self.assertRaises(MeasurementError):
                metrics.collect(target, raw, sha(raw))
        with self.assertRaises(MeasurementError):
            metrics.collect(target, archive(reports()), "0"*64)

    def test_no_guessing_missing_scope_or_duplicate_names(self):
        data = reports()
        data["after"]["opportunity_sites"]["verified_paths"] = []
        self.assertEqual(collect(data)["values"]["functions"], [])
        data = reports()
        data["before"]["supplementary"]["python_complexity"]["files"]["src/app.py"]["cyclomatic"] *= 2
        self.assertEqual(collect(data)["values"]["functions"], [])
        data = reports()
        data["diff"]["supplementary"]["python_complexity"]["status"] = "not_comparable"
        observations = collect(data)["values"]
        self.assertEqual(observations["totals"], {"S": 1, "U": 0})
        self.assertEqual(observations["functions"], [])
        for source_change in ({"content": "call(check)"}, {"revision": HEAD}, {"line_start": 4}):
            p = projection()
            p.sources[0].update(source_change)
            self.assertEqual(collect(target=p)["values"]["functions"], [])


EXAMPLE = (Path(__file__).resolve().parents[1] / "SPECS/contracts/speclink-m8.example.json").read_bytes()
DIGEST = json.loads(EXAMPLE)["reviewDigest"]


class BlobAPI:
    def __init__(self):
        self.data = {"app.hc": b"Application\n", "app.hcs": b"Application:\n  enabled: true\n",
                     "src/app.py": b"def check():\n    pass\n"}
        self.ids = {hashlib.sha1(f"blob {len(body)}\0".encode() + body).hexdigest(): path
                    for path, body in self.data.items()}

    def get(self, endpoint):
        if endpoint.endswith("/trees/" + HEAD + "?recursive=1"):
            return {"truncated": False, "tree": [
                dict(path=path, mode="100644", type="blob", sha=digest, size=len(self.data[path]))
                for digest, path in self.ids.items() if path in self.data]}
        raw = self.data[self.ids[endpoint.split("/")[-1]]]
        return {"encoding": "base64", "content": base64.b64encode(raw).decode()}


def experiment(target, api):
    data = dict.fromkeys(("context", "build", "target", "policy", "run_link", "passport", "plan", "settings"), "a"*64)
    data.update(dict.fromkeys(("resolver", "operation", "metric_version", "obligation", "spec"), "Example"))
    data.update(profile=EXPERIMENT, declaration_revision=BASE, head_sha=HEAD, producer_revision=BASE,
                units=dict(loss="baseline_covered_ends", removal="labelled_background_points"),
                report_sha256=sha(EXAMPLE), review_digest=DIGEST, origin="direct", split="holdout",
                build_matches_head=True, mode="single_build", pointer="/acceptance/0",
                selector="PlaneGate", resolved_path=["PlaneGate"], resolved_count=1,
                control="PlaneGate", output="Plateaus", factor="1.25", criterion_matches_obligation=True,
                inputs={key: {"path": path, "sha256": sha(body)}
                        for key, (path, body) in zip(("map", "sheet", "implementation"), api.data.items())})
    grant = dict(receipt_sha256=intake.digest(data), profile=EXPERIMENT, declaration_revision=BASE,
                 review=asdict(target.review), source_id="after", architecture_id="#policy",
                 display="single_build_goals.v1")
    return data, grant


class ExperimentTests(unittest.TestCase):
    def test_closed_profile_and_independent_digests(self):
        self.assertEqual(speclink.decode(EXAMPLE, sha(EXAMPLE), DIGEST)["result"], "met")
        data = json.loads(EXAMPLE)
        data["loss"]["met"] = False
        data["result"] = "unmet"
        raw = intake.encoded(data)
        self.assertEqual(speclink.decode(raw, sha(raw), DIGEST)["result"], "unmet")
        with self.assertRaises(MeasurementError):
            speclink.decode(raw, sha(EXAMPLE), DIGEST)
        with self.assertRaises(MeasurementError):
            speclink.decode(raw, sha(raw), "sha256:" + "0"*64)
        for bad in (True, 1.0, 3, -1):
            data["loss"]["numerator"] = bad
            malformed = intake.encoded(data)
            with self.assertRaises(MeasurementError):
                speclink.decode(malformed, sha(malformed), DIGEST)
        for bad in (b'{"result":"met",' + EXAMPLE[1:], EXAMPLE + b" "*4096,
                    EXAMPLE.replace(b'"met"', b'"unmet"'), intake.encoded(dict(json.loads(EXAMPLE), comparable=1))):
            with self.assertRaises((MeasurementError, FeedbackError)):
                speclink.decode(bad, sha(bad), DIGEST)

    def test_withheld_is_not_zero(self):
        data = {k: v for k, v in json.loads(EXAMPLE).items() if k not in speclink._GOALS}
        for reason, comparable in (("missing_policy", True), ("incompatible_comparison", False)):
            data.update(reason=reason, result="withheld", comparable=comparable)
            raw = intake.encoded(data)
            self.assertEqual(speclink.decode(raw, sha(raw), DIGEST)["reason"], reason)
            wrong = intake.encoded(dict(data, comparable=not comparable))
            with self.assertRaises(MeasurementError):
                speclink.decode(wrong, sha(wrong), DIGEST)

    def test_tracked_binding_and_separate_scopes(self):
        target, api = projection(), BlobAPI()
        data, grant = experiment(target, api)
        experiment_record = speclink.collect(target, intake.encoded(data), EXAMPLE, grant, api)
        block = render_suffix(target.review, [collect(), experiment_record])
        self.assertEqual(block.count("<details>"), 2)
        self.assertIn("PlaneGate ×1.25 → Plateaus", block)
        self.assertIn("admission=not_evaluated", block)
        self.assertNotIn(DIGEST, block)
        with self.assertRaises(MeasurementError):
            speclink.collect(replace(target, nodes=target.nodes * 2), intake.encoded(data), EXAMPLE, grant, api)
        for key, value in (("selector", "MovedGate"), ("resolved_count", 2), ("split", "tuning"),
                           ("output", "@mention"), ("criterion_matches_obligation", False)):
            changed = intake.encoded(dict(data, **{key: value}))
            pin = grant if key == "selector" else dict(grant, receipt_sha256=sha(changed))
            with self.assertRaises(MeasurementError):
                speclink.collect(target, changed, EXAMPLE, pin, api)
        del api.data["app.hcs"]
        with self.assertRaises(MeasurementError):
            speclink.collect(target, intake.encoded(data), EXAMPLE, grant, api)
