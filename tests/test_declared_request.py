import copy
import unittest

from hyperreview import intake, model_contract, relation_plan, relation_sheet
from hyperreview.codex_provider import _codex_schema
from hyperreview.render import _text, render_compact_preview
from test_declarative_intake import DeclaredGitHub, PATH_971, grant
from test_intake import REPO
from test_model_contract import valid_result


class DeclaredRequestTests(unittest.TestCase):
    def setUp(self):
        self.pack = intake.collect(REPO, 761, DeclaredGitHub(), declarative_grants=[grant()])
        self.request = model_contract.prepare_request(self.pack)
        self.fact = next(item for item in self.request["declared_facts"] if item["predicate"] == "motivated_by")

    def test_fact_is_bound_to_pinned_blob_and_field_pointers(self):
        model_contract.validate_request(self.request)
        self.assertEqual(self.fact["revision"], self.request["head_sha"])
        self.assertEqual(self.fact["subject_pointer"], "/proposal_handle/handle_value")
        self.assertNotIn("content", self.fact)
        tampered = copy.deepcopy(self.request)
        tampered["declared_facts"][0]["subject"] = "forged"
        tampered["request_digest"] = intake.digest({k: v for k, v in tampered.items() if k != "request_digest"})
        with self.assertRaises(model_contract.ContractError):
            model_contract.validate_request(tampered)

    def test_fact_reference_is_available_only_for_granted_request(self):
        variants = _codex_schema(self.request)["properties"]["relations"]["items"]["anyOf"]
        self.assertTrue(any(self.fact["id"] in variant["properties"]["source_refs"]["items"]["enum"]
                            for variant in variants))
        no_grants = model_contract.prepare_request(intake.collect(REPO, 761, DeclaredGitHub()))
        self.assertNotIn("declared_facts", no_grants)
        selected = model_contract.prepare_request(self.pack, include_paths=["app.py"])
        self.assertNotIn("declared_facts", selected)

    def test_grant_cannot_make_context_look_changed(self):
        self.pack["files"][-1]["status"] = "context"
        self.pack["evidence_digest"] = intake.digest({k: v for k, v in self.pack.items() if k != "evidence_digest"})
        with self.assertRaises(model_contract.ContractError):
            model_contract.prepare_request(self.pack)

    def test_second_saved_case_and_model_budget(self):
        pack = intake.collect(REPO, 761, DeclaredGitHub(fixture="pr971-proposal.json", path=PATH_971),
                              declarative_grants=[grant(path=PATH_971)])
        request = model_contract.prepare_request(pack)
        self.assertEqual(len(request["declared_facts"]), 2)
        self.assertTrue(all("0245-runtime-criterion-lens" in item["subject"]
                            for item in request["declared_facts"]))
        small = model_contract.prepare_request(pack, max_source_bytes=100)
        self.assertNotIn("declared_facts", small)
        self.assertIn("source_byte_limit", [item["reason"] for item in small["omissions"]])
        model_contract.validate_request(small)

    def test_full_length_declared_endpoints_survive_relation_conversion(self):
        fact = copy.deepcopy(self.fact)
        fact.update(subject="A" * 192, object="B" * 192)
        fact["id"] = "src_" + intake.digest({key: value for key, value in fact.items() if key != "id"})
        request = copy.deepcopy(self.request)
        request["declared_facts"] = [fact]
        request["request_digest"] = intake.digest({key: value for key, value in request.items() if key != "request_digest"})
        model_contract.validate_request(request)
        row = {"owner_id": "#App", "from": fact["subject"], "to": fact["object"],
               "kind": "declared_relation", "side": "after", "basis": "declaration",
               "explanation": "Declared.", "source_refs": [fact["id"]]}
        result = valid_result(request)
        result["claims"] = relation_plan.to_claims([row], request, result["identity_map"])
        model_contract.validate_result(result, request)
        self.assertIn(fact["subject"], relation_sheet.build(request, result)["after"]["content"])
        schema = relation_plan.schema(request)
        self.assertEqual(schema["items"]["properties"]["from"]["maxLength"], 192)

    def test_declared_relation_can_be_rendered_but_not_as_a_call(self):
        result = valid_result(self.request)
        row = {"owner_id": "#App", "from": self.fact["subject"], "to": self.fact["object"],
               "kind": "declared_relation", "side": "after", "basis": "declaration",
               "explanation": "Заявленная связь.", "source_refs": [self.fact["id"]]}
        result["claims"] = relation_plan.to_claims([row], self.request, result["identity_map"])
        model_contract.validate_result(result, self.request)
        self.assertIn("declared_relation", relation_sheet.build(self.request, result)["after"]["content"])
        receipt = {"stage": "projections_validated", "request_digest": self.request["request_digest"],
                   "result_digest": intake.digest(result), "compiler_sha256": "f" * 64}
        receipt["relationship_sheets"] = relation_sheet.build(self.request, result)
        receipt["relationship_properties_sha256"] = relation_sheet.properties_digest(receipt["relationship_sheets"])
        diff = {"version": "hypercode.diff/v1", "changes": [{"kind": "added", "node": "Application#App"}]}
        preview = render_compact_preview(self.request, result, receipt, diff).decode()
        self.assertIn(_text(self.fact["subject_pointer"]), preview)
        self.assertIn(_text(self.fact["predicate"]), preview)
        self.assertIn("/blob/" + self.fact["revision"] + "/", preview)
        row.update(kind="calls", basis="source_analysis")
        with self.assertRaises(relation_plan.RelationValidationError):
            relation_plan.to_claims([row], self.request, result["identity_map"])


if __name__ == "__main__":
    unittest.main()
