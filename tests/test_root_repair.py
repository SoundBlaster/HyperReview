import json
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator

from hyperreview import codex_provider as provider, intake, model_contract, root_repair, worker_generation
from hyperreview.composition_plan import CompositionPlanError
from hyperreview.generation_diagnostics import Capture
from test_codex_provider import make_plan, make_request


class RootRepairTests(unittest.TestCase):
    def setUp(self):
        self.request = make_request(paired=True)
        self.plan = make_plan(self.request)
        self.plan["nodes"].append(dict(self.plan["nodes"][0], id="scoring", after_type="Scoring",
                                       before_type=None, before_refs=[]))
        self.patch = {"plan_digest": intake.digest(self.plan), "after": [
            {"node_id": "assessment", "parent_id": None},
            {"node_id": "scoring", "parent_id": "assessment"}]}
        self.config = provider.CodexConfig(executable=sys.executable, timeout_seconds=150,
                                           attempt_limit_seconds=120, allow_cloud_source=True)

    def test_only_roots_are_changed_and_raw_patch_is_retained(self):
        original = deepcopy(self.plan)
        with tempfile.TemporaryDirectory() as root, patch.object(provider, "_image_feature"), \
                patch.object(provider, "_one_attempt", side_effect=[
                    (self.plan, (500, 30), False), (self.patch, (90, 10), False)]) as model:
            diagnostics = Capture(Path(root), self.request, {}, {})
            run = provider.generate(self.request, self.config, diagnostics=diagnostics)
            first, second = model.call_args_list
            self.assertEqual(first.args[3]["properties"].keys(), self.plan.keys())
            schema, prompt = second.args[3:5]
            Draft202012Validator(schema).validate(self.patch)
            self.assertEqual(set(schema["properties"]), {"after", "plan_digest"})
            self.assertNotIn("def assess", prompt)
            self.assertNotIn("untrusted_rejected_plan", prompt)
            self.assertEqual(json.loads((diagnostics.path / "candidate-2.json").read_bytes()), self.patch)
        self.assertEqual(original, self.plan)
        original["nodes"][1]["after_parent"] = "assessment"
        self.assertEqual(run["plan"], original)
        model_contract.validate_result(run["result"], self.request)
        receipt = run["receipt"]
        self.assertEqual(receipt["repair_errors"], ["root_count"])
        self.assertEqual(receipt["input_tokens"], 590)
        self.assertEqual(receipt["attempts"][1]["root_patch_digest"], intake.digest(self.patch))
        self.assertEqual(receipt["provider_plan_digest"], intake.digest(original))

    def test_local_guard_rejects_wrong_plan_side_fields_duplicate_and_missing_edits(self):
        for change in (
            {"plan_digest": "0" * 64}, {"before": []}, {"nodes": []},
            {"after": [self.patch["after"][0]] * 2}, {"after": []},
            {"after": [self.patch["after"][0], {"node_id": "scoring", "parent_id": "missing"}]},
            {"after": [self.patch["after"][0], dict(self.patch["after"][1], reason="rewrite")]},
        ):
            with self.subTest(change=change), self.assertRaises(CompositionPlanError):
                root_repair.apply(self.plan, dict(self.patch, **change))

    def test_repair_cannot_move_nonroot_or_create_cycle(self):
        self.plan["nodes"].append(dict(self.plan["nodes"][1], id="grading", after_type="Grading",
                                       after_parent="scoring"))
        self.patch["plan_digest"] = intake.digest(self.plan)
        wrong = deepcopy(self.patch)
        wrong["after"][1]["node_id"] = "grading"
        with self.assertRaises(CompositionPlanError):
            root_repair.apply(self.plan, wrong)
        self.patch["after"][1]["parent_id"] = "grading"
        with patch.object(provider, "_image_feature"), patch.object(provider, "_one_attempt", side_effect=[
                (self.plan, None, False), (self.patch, None, False)]) as model:
            with self.assertRaisesRegex(provider.CodexError, "root_count, graph_cycle"):
                provider.generate(self.request, self.config)
        self.assertEqual(model.call_count, 2)

    def test_rootless_side_allows_one_promotion(self):
        self.plan["nodes"][0]["after_parent"] = "scoring"
        self.plan["nodes"][1]["after_parent"] = "assessment"
        change = {"plan_digest": intake.digest(self.plan), "after": [self.patch["after"][0]]}
        schema, _ = root_repair.request(self.plan, [])
        Draft202012Validator(schema).validate(change)
        repaired = root_repair.apply(self.plan, change)
        self.assertIsNone(repaired["nodes"][0]["after_parent"])
        self.assertEqual(repaired["nodes"][1]["after_parent"], "assessment")

    def test_deadlines_share_one_worker_budget_and_keep_compile_reserve(self):
        self.assertEqual(worker_generation._model_budget(179.9), 150)
        self.assertEqual(worker_generation._model_budget(300), 240)
        self.assertEqual(worker_generation._model_budget(30), 25)
        self.assertLess(worker_generation._model_budget(1), 1)
        deadlines = []
        clock = [100.]

        def invoke(*args):
            deadlines.append(args[6])
            if len(deadlines) == 1:
                clock[0] += 74
                return self.plan, None, False
            raise provider.CodexError("Codex CLI timed out")

        with tempfile.TemporaryDirectory() as root, patch.object(provider, "_image_feature"), \
                patch.object(provider.time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(provider, "_one_attempt", side_effect=invoke):
            diagnostics = Capture(Path(root), self.request, {}, {})
            with self.assertRaisesRegex(provider.CodexError, "timed out"):
                provider.generate(self.request, self.config, diagnostics=diagnostics)
            self.assertEqual(diagnostics.attempts[0]["code"], "root_count")
            self.assertEqual(len(diagnostics.attempts), 1)
        self.assertEqual(deadlines, [220., 250.])
