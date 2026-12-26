import hashlib
import json
from pathlib import Path
import unittest

from hyperreview.declarative_facts import (DeclarativeEvidenceError, Grant, MAX_BYTES,
                                           RelationRule, extract)


FIXTURES = Path(__file__).parent / "fixtures" / "declarative_evidence"
CASES = (
    ("pr970-proposal.json", "40648e4ec56edf92b965fa24bec2b72a0dff20a3",
     "proposal_lane/nodes/proposal--0244-product-graph-lenses--7ef8e07e.json",
     "d767ba7b53aa846d1b743741d1a3cf36990aad25e0cf9f8978606930c7f37c29", "0244-product-graph-lenses"),
    ("pr971-proposal.json", "e30c3dfb2ab330814fd8781066552f718a5bf21f",
     "proposal_lane/nodes/proposal--0245-runtime-criterion-lens--c9f130b5.json",
     "faeb5e0afe3e0d7b086921ec0769a02bf698b4b3bc57dfd4e61925a1c925dc6c", "0245-runtime-criterion-lens"),
)


def rule(index, predicate):
    root = f"/proposal_lineage_link/{index}"
    return RelationRule("/proposal_handle/handle_value", root + "/lineage_role",
                        root + "/source_reference", root + "/source_kind",
                        (predicate,), ("intent_layer_node",))


class DeclarativeFactsTests(unittest.TestCase):
    def setUp(self):
        name, self.revision, self.path, self.sha, _ = CASES[0]
        self.raw = (FIXTURES / name).read_bytes()
        self.grant = Grant(self.path, (rule(2, "motivated_by"), rule(3, "derived_from")))

    def extract(self, raw=None, **kwargs):
        return extract(self.raw if raw is None else raw, path=kwargs.get("path", self.path),
                       revision=kwargs.get("revision", self.revision), side=kwargs.get("side", "after"),
                       expected_sha256=kwargs.get("sha", self.sha), grant=kwargs.get("grant", self.grant))

    def test_pinned_pr_fixtures_preserve_roles_and_field_provenance(self):
        for name, revision, path, sha, slug in CASES:
            with self.subTest(pr=name):
                blob = (FIXTURES / name).read_bytes()
                self.assertEqual(hashlib.sha256(blob).hexdigest(), sha)
                facts = extract(blob, path=path, revision=revision, side="after", expected_sha256=sha,
                                grant=Grant(path, (rule(2, "motivated_by"), rule(3, "derived_from"))))
                self.assertEqual([f["predicate"] for f in facts], ["motivated_by", "derived_from"])
                self.assertEqual([f["object"] for f in facts], ["user_intent::" + slug, "operator_request::" + slug])
                self.assertTrue(all(f["kind"] == "declared_relation" for f in facts))
                self.assertTrue(all(f["subject"] == "proposal::" + slug for f in facts))
                self.assertEqual(facts[1]["source"]["object_pointer"], "/proposal_lineage_link/3/source_reference")
                self.assertEqual(facts[1]["source"]["content_sha256"], sha)
                self.assertEqual(facts[1]["source"]["revision"], revision)
                self.assertEqual(facts[1]["source"]["coverage"], "selected_fields")

    def test_rejects_changed_bytes_or_unapproved_path_and_revision(self):
        for options in ({"raw": self.raw+b" ", "sha": self.sha}, {"path": "../node.json"},
                        {"path": "other.json"}, {"revision": "a"*39}, {"side": "unknown"}):
            with self.subTest(options=options), self.assertRaises(DeclarativeEvidenceError):
                self.extract(**options)

    def test_rejections_distinguish_missing_mismatch_and_sensitive_without_content(self):
        with self.assertRaises(DeclarativeEvidenceError) as mismatch:
            self.extract(raw=self.raw + b" ")
        self.assertEqual(str(mismatch.exception), "digest_mismatch")
        with self.assertRaises(DeclarativeEvidenceError) as missing:
            self.extract(grant=Grant(self.path, (rule(9, "derived_from"),)))
        self.assertEqual(str(missing.exception), "missing_field")
        blob = self.raw.replace(b'{', b'{"api_token":"redacted",', 1)
        with self.assertRaises(DeclarativeEvidenceError) as secret:
            self.extract(raw=blob, sha=hashlib.sha256(blob).hexdigest())
        self.assertEqual(str(secret.exception), "sensitive_content")

    def test_escaped_secrets_in_keys_and_unselected_values_are_rejected(self):
        for insert in (b'"note":"\\u0067hp_abcdefgh",', b'"api_\\u0074oken":"x",',
                       b'"nested":{"items":["\\u0067hp_abcdefgh"]},'):
            blob = self.raw.replace(b'{', b'{' + insert, 1)
            with self.subTest(insert=insert), self.assertRaises(DeclarativeEvidenceError) as error:
                self.extract(raw=blob, sha=hashlib.sha256(blob).hexdigest())
            self.assertEqual(error.exception.code, "sensitive_content")
        blob = self.raw.replace(b'user_intent::0244-product-graph-lenses', b'\\u0067hp_abcdefgh')
        with self.assertRaises(DeclarativeEvidenceError) as error:
            self.extract(raw=blob, sha=hashlib.sha256(blob).hexdigest())
        self.assertEqual(error.exception.code, "sensitive_content")

    def test_path_policy_cannot_be_bypassed_by_grant(self):
        for path in (".codex/agent.json", "secrets/data.json", "mcp.json", "a/../node.json"):
            with self.subTest(path=path), self.assertRaises(DeclarativeEvidenceError):
                self.extract(path=path, grant=Grant(path, (rule(2, "motivated_by"),)))

    def test_rejects_missing_or_unapproved_predicate_and_object_kind(self):
        for chosen in (rule(4, "derived_from"), rule(2, "derived_from"),
                       RelationRule("/proposal_handle/handle_value", "/proposal_lineage_link/2/lineage_role",
                                    "/proposal_lineage_link/2/source_reference", "/proposal_lineage_link/2/source_kind",
                                    ("motivated_by",), ("runtime_artifact",))):
            with self.subTest(rule=chosen), self.assertRaises(DeclarativeEvidenceError):
                self.extract(grant=Grant(self.path, (rule(3, "derived_from"), chosen)))

    def test_rejects_ambiguous_invalid_and_sensitive_content(self):
        # Every decodable sample retains the selected fields; each would pass
        # if the guard under test silently ignored the unrelated malicious data.
        samples = (self.raw.replace(b'{', b'{"irrelevant":1,"irrelevant":2,', 1),
                   self.raw.replace(b'{', b'{"token":"redacted",', 1),
                   self.raw.replace(b'{', b'{"irrelevant":NaN,', 1),
                   self.raw + b'\xff',
                   self.raw.replace(b'{', b'{"deep":'+b'['*33+b'0'+b']'*33+b',', 1),
                   self.raw+b' '*(MAX_BYTES-len(self.raw)+1))
        for blob in samples:
            with self.subTest(blob=blob[:24]), self.assertRaises(DeclarativeEvidenceError):
                self.extract(raw=blob, sha=hashlib.sha256(blob).hexdigest())

    def test_only_granted_scalars_are_returned(self):
        output = json.dumps(self.extract())
        original = json.loads(self.raw)
        self.assertNotIn(original["title"], output)
        self.assertNotIn(original["proposal_payload"]["recommended_action"], output)

    def test_rejects_free_text_and_unsafe_pointers(self):
        source = json.loads(self.raw)
        source["proposal_lineage_link"][2]["source_reference"] = "unbounded free text"
        blob = json.dumps(source).encode()
        with self.assertRaises(DeclarativeEvidenceError):
            self.extract(raw=blob, sha=hashlib.sha256(blob).hexdigest())
        malformed = RelationRule("/proposal_handle/~2", "/x", "/y", "/z", ("x",), ("y",))
        with self.assertRaises(DeclarativeEvidenceError):
            self.extract(grant=Grant(self.path, (malformed,)))


if __name__ == "__main__":
    unittest.main()
