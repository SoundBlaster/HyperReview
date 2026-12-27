import copy
import unittest

from hyperreview import intake, paired_counts, speclink
from hyperreview.criterion_binding import Mapping
from hyperreview.feedback import FeedbackError
from hyperreview.measurements import OUTCOMES, MeasurementError, render_suffix, renderer_version, sha
from test_measurements import BlobAPI, EXAMPLE, collect, experiment, projection


REVISION = "c" * 40


def pointers():
    return dict(schema_version=2, revision=REVISION, passport_digest="sha256:" + "a"*64,
                plan_digest="sha256:" + "a"*64, pointers=[
                    dict(criterion="assigned", node_id="DEMO-0044", pointer="/acceptance/0"),
                    dict(criterion="complete", node_id="DEMO-0048", pointer="/acceptance/0")])


def paired(target, api):
    receipt, grant = experiment(target, api)
    metrics = dict(local=dict(metric="CorrectItems", criterion="assigned"),
                   consumer=dict(metric="CompleteResults", criterion="complete"))
    grant.update(profile=OUTCOMES, display="scoped_counts.v1", mapping=pointers(),
                 declaration_revision=REVISION, metrics=metrics)
    for key in ("review_digest", "policy", "target", "units", "factor", "spec", "output",
                "pointer", "obligation"):
        del receipt[key]
    receipt.update(profile=OUTCOMES, environment="synthetic", cohort="8"*64,
                   declaration_revision=REVISION, control="Grouping", selector="Grouping", resolved_path=["Grouping"])
    report = dict(kind="paired_counts", comparable=True, admission="not_evaluated",
                  trust="provider_reported", head_sha=target.review.head_sha, declaration_revision=REVISION,
                  environment="synthetic", cohort="8"*64, metric_version="Example",
                  build="a"*64, run_link="a"*64, settings="a"*64, context="a"*64,
                  passport="a"*64, plan="a"*64, rows=[
                      dict(scope="local", metric="CorrectItems", criterion="assigned", node_id="DEMO-0044",
                           pointer="/acceptance/0", baseline=61, variant=74, denominator=80),
                      dict(scope="consumer", metric="CompleteResults", criterion="complete", node_id="DEMO-0048",
                           pointer="/acceptance/0", baseline=2, variant=2, denominator=5)])
    receipt["report_sha256"] = intake.digest(report)
    grant["receipt_sha256"] = intake.digest(receipt)
    return report, receipt, grant


class CriterionTests(unittest.TestCase):
    def setUp(self):
        self.target, self.api = projection(), BlobAPI()
        self.report, self.receipt, self.grant = paired(self.target, self.api)

    def record(self, report=None, receipt=None, grant=None):
        raw = intake.encoded(report or self.report)
        data = intake.encoded(dict(receipt or self.receipt, report_sha256=sha(raw)))
        grant = dict(grant or self.grant, receipt_sha256=sha(data))
        return paired_counts.collect(self.target, data, raw, grant, self.api)

    def test_distinct_criteria_share_pointer_and_keep_separate_denominators(self):
        record = self.record()
        rows = record["values"]["rows"]
        self.assertEqual(rows["consumer"]["address"]["revision"], REVISION)
        block = render_suffix(self.target.review, [collect(), record])
        self.assertEqual(block.count("<details>"), 2)
        self.assertIn("Симуляция · одна сборка", block)
        self.assertIn("Локальная метрика** · `CorrectItems` · 61/80 → 74/80", block)
        self.assertIn("Результат для пользователя** · `CompleteResults` · 2/5 → 2/5", block)
        self.assertIn("DEMO-0044#/acceptance/0", block)
        self.assertIn("DEMO-0048#/acceptance/0", block)
        self.assertEqual(block.count(REVISION[:12]), 2)
        self.assertIn("admission=not_evaluated", block)
        for private in ("cohort", "assigned", "report_sha256", REVISION, "app.hcs", " · met"):
            self.assertNotIn(private, block)
        self.report["rows"].reverse()
        self.assertEqual(render_suffix(self.target.review, [collect(), self.record()]), block)

    def test_absence_has_no_inferred_value_and_zero_is_visible(self):
        for row, missing in zip(self.report["rows"], ("Результат для пользователя", "Локальная метрика")):
            item = self.record(dict(self.report, rows=[dict(row, variant=0)]))
            block = render_suffix(self.target.review, [item])
            self.assertIn(f"**{missing}** · нет отдельного измерения", block)
            self.assertIn(" → 0/", block)
            self.assertEqual(block.count("/acceptance/"), 1)

    def test_reject_moved_ambiguous_or_unreviewed_criteria(self):
        first, second = pointers()["pointers"]
        for fields in (dict(node_id=second["node_id"]), dict(criterion=second["criterion"]),
                       dict(pointer="/acceptance/1"), dict(pointer="/acceptance/00"),
                       dict(scope="consumer"), dict(metric="CompleteResults"), dict(metric="@user")):
            report = copy.deepcopy(self.report)
            report["rows"][0].update(fields)
            with self.subTest(fields=fields), self.assertRaises(MeasurementError):
                self.record(report)
        for other in (first, dict(first, criterion="third"), dict(first, node_id="DEMO-0050"),
                      dict(second, pointer="/acceptance/-1"), dict(second, node_id="bad\nnode")):
            with self.assertRaises(MeasurementError):
                Mapping.parse(dict(pointers(), pointers=[first, other]))
        for key, value in (("passport", "0"*64), ("plan", "0"*64), ("declaration_revision", "e"*40)):
            with self.subTest(key=key), self.assertRaises(MeasurementError):
                self.record(dict(self.report, **{key: value}), dict(self.receipt, **{key: value}),
                            dict(self.grant, **{key: value}))

    def test_reject_cross_run_untrusted_and_out_of_scope_reports(self):
        for change in (dict(comparable=1), dict(trust="verified"), dict(admission="admitted"),
                       dict(rows=[]), dict(rows=self.report["rows"][:1]*2), dict(environment="field"),
                       dict(case_id="private"), dict(kind="criterion_evaluation"),
                       *({key: "0"*64} for key in paired_counts._PINS)):
            with self.subTest(change=change), self.assertRaises(MeasurementError):
                self.record(dict(self.report, **change))
        for change in (dict(denominator=0), dict(denominator=True), dict(baseline=-1), dict(variant=81),
                       dict(denominator=2**63), dict(baseline=1.0), dict(hidden="private")):
            with self.subTest(change=change), self.assertRaises(MeasurementError):
                self.record(dict(self.report, rows=[dict(self.report["rows"][0], **change)]))
        for change in (dict(split="tuning"), dict(origin="reconstructed"), dict(build_matches_head=False),
                       dict(mode="two_builds"), dict(resolved_count=2), dict(criterion_matches_obligation=False)):
            with self.subTest(change=change), self.assertRaises(MeasurementError):
                self.record(receipt=dict(self.receipt, **change))
        del self.api.data["app.hcs"]
        with self.assertRaises(MeasurementError):
            self.record()

    def test_closed_data_and_redacted_rendering(self):
        changed = intake.encoded(dict(self.report, rows=self.report["rows"][:1]))
        with self.assertRaisesRegex(MeasurementError, "report_mismatch"):
            paired_counts.collect(self.target, intake.encoded(self.receipt), changed, self.grant, self.api)
        for raw in (b'{"kind":"paired_counts",' + intake.encoded(self.report)[1:],
                    intake.encoded(self.report) + b" " * 4096):
            receipt = intake.encoded(dict(self.receipt, report_sha256=sha(raw)))
            with self.assertRaises((MeasurementError, FeedbackError)):
                paired_counts.collect(self.target, receipt, raw,
                                      dict(self.grant, receipt_sha256=sha(receipt)), self.api)
        item = self.record()
        item["values"]["rows"]["local"]["metric"] = "</details>"
        with self.assertRaises(MeasurementError):
            render_suffix(self.target.review, [item])

    def test_a_reviewed_address_cannot_replace_another_metric_or_criterion(self):
        swapped = copy.deepcopy(self.report)
        one, two = swapped["rows"]
        for key in ("criterion", "node_id", "metric"):
            one[key], two[key] = two[key], one[key]
        with self.assertRaisesRegex(MeasurementError, "scope_mismatch"):
            self.record(swapped)
        self.report["rows"][0]["node_id"] = "DEMO-0048"
        with self.assertRaisesRegex(MeasurementError, "criterion_mismatch"):
            self.record()

    def test_m8_is_local_only_even_when_met_and_old_publication_replays(self):
        data, grant = experiment(self.target, self.api)
        legacy = speclink.collect(self.target, intake.encoded(data), EXAMPLE, grant, self.api)
        self.assertEqual(renderer_version([legacy]), 1)
        self.assertIn("Plateaus · met</summary>", render_suffix(self.target.review, [legacy]))
        data.update(spec="DEMO-0044", obligation="assigned", declaration_revision=REVISION)
        grant.update(mapping=pointers(), display=speclink.MAPPED, declaration_revision=REVISION,
                     receipt_sha256=intake.digest(data))
        record = speclink.collect(self.target, intake.encoded(data), EXAMPLE, grant, self.api)
        self.assertEqual(renderer_version([record]), 2)
        block = render_suffix(self.target.review, [record])
        self.assertIn("**Локальный критерий** · met", block)
        self.assertIn("DEMO-0044#/acceptance/0", block)
        self.assertIn(REVISION[:12], block)
        self.assertIn("**Результат для пользователя** · нет отдельного измерения", block)
        self.assertNotIn(" · met</summary>", block)
        data["spec"] = "DEMO-0048"
        with self.assertRaises(MeasurementError):
            speclink.collect(self.target, intake.encoded(data), EXAMPLE,
                             dict(grant, receipt_sha256=intake.digest(data)), self.api)
        with self.assertRaises(MeasurementError):
            render_suffix(self.target.review, [record, self.record()])
