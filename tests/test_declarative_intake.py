import base64
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

from hyperreview import intake
from test_intake import BASE, HEAD, REPO, FakeGitHub, blob


FIXTURES = Path(__file__).parent / "fixtures" / "declarative_evidence"
PATH = "proposal_lane/nodes/proposal--0244-product-graph-lenses--7ef8e07e.json"
PATH_971 = "proposal_lane/nodes/proposal--0245-runtime-criterion-lens--c9f130b5.json"


def grant(path=PATH, revision=HEAD, side="after"):
    return {"repository": REPO, "pr": 761, "path": path, "revision": revision, "side": side,
            "rules": [{"subject": "/proposal_handle/handle_value",
                       "predicate": "/proposal_lineage_link/2/lineage_role",
                       "object": "/proposal_lineage_link/2/source_reference",
                       "object_kind": "/proposal_lineage_link/2/source_kind",
                       "permitted_predicates": ["motivated_by"],
                       "permitted_object_kinds": ["intent_layer_node"]},
                      {"subject": "/proposal_handle/handle_value",
                       "predicate": "/proposal_lineage_link/3/lineage_role",
                       "object": "/proposal_lineage_link/3/source_reference",
                       "object_kind": "/proposal_lineage_link/3/source_kind",
                       "permitted_predicates": ["derived_from"],
                       "permitted_object_kinds": ["intent_layer_node"]}]}


class DeclaredGitHub(FakeGitHub):
    def __init__(self, *, mode="100644", altered=False, fixture="pr970-proposal.json", path=PATH):
        super().__init__()
        self.path = path
        self.declared = (FIXTURES / fixture).read_bytes()
        self.declared_sha, self.declared_blob = blob(self.declared)
        self.declared_mode = mode
        self.altered = altered

    def get(self, endpoint, query="."):
        if "/git/trees/" in endpoint:
            self.calls.append(endpoint)
            if BASE in endpoint:
                return {"truncated": False, "tree": []}
            return {"truncated": False, "tree": [
                {"path": "app.py", "mode": "100644", "type": "blob", "sha": self.sha, "size": len(self.raw)},
                {"path": self.path, "mode": self.declared_mode, "type": "blob",
                 "sha": self.declared_sha, "size": len(self.declared)}]}
        if endpoint.endswith("/git/blobs/" + self.declared_sha):
            self.calls.append(endpoint)
            altered = bytes([self.declared[0] ^ 1]) + self.declared[1:]
            return ({"encoding": "base64", "content": base64.b64encode(altered).decode()}
                    if self.altered else self.declared_blob)
        return super().get(endpoint, query)


class DeclarativeIntakeTests(unittest.TestCase):
    def test_many_omissions_cannot_overflow_inventory_metadata(self):
        class ManyChanges(FakeGitHub):
            def get(self, endpoint, query="."):
                if "/git/trees/" in endpoint:
                    return {"truncated": False, "tree": [] if BASE in endpoint else [
                        {"path": f"src/{i:04d}-" + "x" * 110 + ".bin", "mode": "100644",
                         "type": "blob", "sha": self.sha, "size": len(self.raw)}
                        for i in range(901)]}
                return super().get(endpoint, query)

        grants = [grant(path=f"missing/{i}-" + "z" * 950 + ".json") for i in range(8)]
        baseline = intake.collect(REPO, 761, ManyChanges())
        pack = intake.collect(REPO, 761, ManyChanges(), declarative_grants=grants)
        self.assertEqual(len(baseline["files"]), len(pack["files"]))
        self.assertTrue(pack["scope"]["declarative_evidence_limited"])
        self.assertLessEqual(len(intake.encoded(pack)), intake.MAX_BYTES)
        self.assertIn("Some operator-granted declarative evidence was omitted", intake.preview(pack))

    def test_omission_metadata_rebalances_existing_source(self):
        api = FakeGitHub(raw=b"x" * 258650)
        pack = intake.collect(REPO, 761, api, declarative_grants=[grant(path="absent.json")])
        self.assertEqual(pack["declarative_evidence"][0]["reason"], "not_in_change_inventory")
        self.assertEqual(len(pack["files"][0]["sources"]), 1)
        self.assertLessEqual(len(intake.encoded(pack)), intake.MAX_BYTES)

    def test_unchanged_referenced_context_is_not_changed_inventory(self):
        class ContextGitHub(FakeGitHub):
            def __init__(self):
                super().__init__(raw=b"See tools/feature_passports/example.json\n")
                self.json_sha, self.json_blob = blob((FIXTURES / "pr970-proposal.json").read_bytes())

            def get(self, endpoint, query="."):
                if "/git/trees/" in endpoint:
                    entries = [{"path": "tools/feature_passports/example.json", "mode": "100644",
                                "type": "blob", "sha": self.json_sha, "size": len((FIXTURES / "pr970-proposal.json").read_bytes())}]
                    if HEAD in endpoint:
                        entries.append({"path": "readme.md", "mode": "100644", "type": "blob",
                                        "sha": self.sha, "size": len(self.raw)})
                    return {"truncated": False, "tree": entries}
                if endpoint.endswith(self.json_sha):
                    return self.json_blob
                return super().get(endpoint, query)

        api = ContextGitHub()
        path = "tools/feature_passports/example.json"
        pack = intake.collect(REPO, 761, api, declarative_grants=[grant(path=path)])
        self.assertTrue(any(item["status"] == "context" and item["after_path"] == path for item in pack["files"]))
        self.assertEqual(pack["declarative_evidence"][0]["reason"], "not_in_change_inventory")

    def test_default_does_not_read_or_expose_excluded_blob(self):
        api = DeclaredGitHub()
        pack = intake.collect(REPO, 761, api)
        self.assertNotIn("declarative_evidence", pack)
        self.assertFalse(any(api.declared_sha in call for call in api.calls))

    def test_exact_grant_collects_only_fields_from_verified_changed_blob(self):
        for fixture, path, slug in (("pr970-proposal.json", PATH, "0244-product-graph-lenses"),
                                    ("pr971-proposal.json", PATH_971, "0245-runtime-criterion-lens")):
            with self.subTest(fixture=fixture):
                api = DeclaredGitHub(fixture=fixture, path=path)
                pack = intake.collect(REPO, 761, api, declarative_grants=[grant(path=path)])
                item, = pack["declarative_evidence"]
                self.assertEqual(item["status"], "extracted")
                self.assertEqual(item["policy"], "operator-declarative-intake.v1")
                self.assertEqual(item["git_blob_sha"], api.declared_sha)
                self.assertEqual(item["content_sha256"], hashlib.sha256(api.declared).hexdigest())
                self.assertEqual(item["facts"][0]["subject"], "proposal::" + slug)
                self.assertEqual(item["facts"][0]["object"], "user_intent::" + slug)
                self.assertEqual(item["facts"][1]["object"], "operator_request::" + slug)
                self.assertEqual(item["facts"][1]["predicate"], "derived_from")
                self.assertNotIn(api.declared.decode(), str(pack))
                self.assertEqual(pack["evidence_digest"], intake.digest({k: v for k, v in pack.items() if k != "evidence_digest"}))

    def test_revision_mismatch_fails_before_blob_read(self):
        api = DeclaredGitHub()
        pack = intake.collect(REPO, 761, api, declarative_grants=[grant(revision="c"*40)])
        self.assertEqual(pack["declarative_evidence"][0]["reason"], "revision_mismatch")
        self.assertFalse(any(api.declared_sha in call for call in api.calls))

    def test_tampered_blob_and_symlink_are_omitted(self):
        for api, expected in ((DeclaredGitHub(altered=True), "blob_integrity_failure"),
                              (DeclaredGitHub(mode="120000"), "symlink_or_nonregular")):
            with self.subTest(expected=expected):
                pack = intake.collect(REPO, 761, api, declarative_grants=[grant()])
                item, = pack["declarative_evidence"]
                self.assertEqual((item["status"], item["reason"], item["facts"]), ("omitted", expected, []))

    def test_invalid_or_duplicate_grant_is_rejected_before_api_access(self):
        for grants in ([grant(path=".codex/settings.json")], [grant(), grant()],
                       [{**grant(), "repository": "foreign/repo"}], []):
            api = DeclaredGitHub()
            with self.subTest(grants=grants), self.assertRaises(intake.IntakeError):
                intake.collect(REPO, 761, api, declarative_grants=grants)
            self.assertEqual(api.calls, [])

    def test_grant_for_another_pr_never_reads_blob(self):
        api = DeclaredGitHub()
        pack = intake.collect(REPO, 761, api, declarative_grants=[{**grant(), "pr": 762}])
        self.assertNotIn("declarative_evidence", pack)
        self.assertFalse(any(api.declared_sha in call for call in api.calls))

    def test_cli_grant_file_must_be_owner_private_and_not_a_symlink(self):
        from hyperreview.__main__ import _load_declarative_grants
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            path = root / "grants.json"
            path.write_text(json.dumps([grant()]))
            path.chmod(0o600)
            self.assertEqual(_load_declarative_grants(path), [grant()])
            path.chmod(0o644)
            with self.assertRaises(intake.IntakeError):
                _load_declarative_grants(path)
            path.chmod(0o600)
            link = root / "link.json"
            os.symlink(path, link)
            with self.assertRaises(intake.IntakeError):
                _load_declarative_grants(link)

    def test_large_granted_blob_does_not_bypass_existing_limit(self):
        from unittest.mock import patch
        api = DeclaredGitHub()
        with patch("hyperreview.declarative_facts.MAX_BYTES", 32):
            pack = intake.collect(REPO, 761, api, declarative_grants=[grant()])
        self.assertEqual(pack["declarative_evidence"][0]["reason"], "input_byte_limit")
        self.assertFalse(any(api.declared_sha in call for call in api.calls))


if __name__ == "__main__":
    unittest.main()
