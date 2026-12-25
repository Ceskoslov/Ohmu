import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from compare_evaluations import PINS, compare, outcome
from evaluation_review import review_evaluation, sha256, validate_manifest


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


def source_version(source, revision, artifact):
    return {
        "source_id": "src-" + source * 64,
        "revision": "sha256:" + revision * 64,
        "artifact": "sha256:" + artifact * 64,
    }


def answer(*, fact=None, contradiction=None):
    return {
        "facts": [fact] if fact else [],
        "synthesis": [],
        "contradictions": [contradiction] if contradiction else [],
        "evidence_gaps": [],
    }


class ComparisonTests(unittest.TestCase):
    def test_rejections_are_never_abstentions(self):
        for reason, expected in [
            ("invalid type: string", "answer_schema"),
            ("missing field `citations`", "answer_schema"),
            ("source/catalog error: citation quote does not match its immutable UTF-8 source span",
             "citation_span_mismatch"),
            ("model request failed: final request exceeds input token budget (10 > 9)", "input_budget"),
            ("query cancelled", "other_rejection"),
        ]:
            self.assertEqual(outcome(dict(accepted=False, abstained=True, reason=reason)), expected)

    def test_new_baseline_still_requires_identical_evidence(self):
        run = {**dict.fromkeys(PINS, "original"), "model_deployment": "v1"}
        before = {"run": run, "settings": {}, "outcomes": {}}
        after = {**before, "run": {**run, "model_deployment": "v2", "token_counter_sha256": "changed"}}
        with self.assertRaisesRegex(ValueError, "pins differ"):
            compare(before, after)
        self.assertTrue(compare(before, after, new_baseline=True)["new_baseline"])
        after["run"]["snapshot_id"] = "changed"
        with self.assertRaisesRegex(ValueError, "pins differ"):
            compare(before, after, new_baseline=True)

    def test_changed_comparison_inputs(self):
        run = dict.fromkeys(PINS, "original")
        before = {"run": run, "settings": {}, "outcomes": {}}
        for key in PINS:
            with self.assertRaisesRegex(ValueError, "pins differ"):
                compare(before, {**before, "run": {**run, key: "changed"}})


class EvaluationReviewTests(unittest.TestCase):
    def setUp(self):
        self.north = source_version("a", "1", "2")
        self.south = source_version("b", "3", "4")
        self.stale = source_version("a", "5", "6")
        self.snapshot = {
            "schema_version": 1,
            "id": "sha256:" + "9" * 64,
            "sources": [self.north, self.south],
        }
        cases = [
            {
                "id": "unsupported-claim",
                "question": "Was the gate open at 18:00?",
                "expected_sources": [self.north["source_id"]],
                "expected_abstain": False,
            },
            {
                "id": "conflict",
                "question": "关于 gate 的记录是否一致？",
                "expected_sources": [self.north["source_id"], self.south["source_id"]],
                "expected_abstain": False,
            },
            {
                "id": "stale",
                "question": "旧版手册能否证明今天的状态？",
                "expected_sources": [],
                "expected_abstain": True,
            },
        ]
        self.cases_bytes = json_bytes(cases)
        self.manifest = {
            "schema_version": 1,
            "suite_id": "gate-example",
            "snapshot_id": self.snapshot["id"],
            "cases_sha256": sha256(self.cases_bytes),
            "cases": [
                {
                    "id": "unsupported-claim", "language": "en", "scenario": "answerable",
                    "source_versions": [self.north],
                },
                {
                    "id": "conflict", "language": "mixed", "scenario": "conflicting_sources",
                    "source_versions": [self.north, self.south],
                },
                {
                    "id": "stale", "language": "zh", "scenario": "stale_revision",
                    "source_versions": [self.north], "stale_source_versions": [self.stale],
                },
            ],
        }
        self.evaluation = {
            "schema_version": 1,
            "snapshot_id": self.snapshot["id"],
            "snapshot_sha256": sha256(json_bytes(self.snapshot)),
            "cases_sha256": sha256(self.cases_bytes),
            "manifest_sha256": sha256(json_bytes(self.manifest)),
            "results": [
                {
                    "id": "unsupported-claim", "accepted": True,
                    "answer": answer(fact={
                        "text": "The gate was open at 18:00.",
                        "citations": [{"quote": "The gate was open at 12:00."}],
                    }),
                },
                {
                    "id": "conflict", "accepted": True,
                    "answer": answer(contradiction={
                        "text": "The north and south logs disagree about the state at 12:00.",
                        "citations": [
                            {"quote": "The gate was open at 12:00."},
                            {"quote": "The gate was shut at 12:00."},
                        ],
                    }),
                },
                {"id": "stale", "accepted": False, "answer": {}},
            ],
        }
        self.labels = {
            "schema_version": 1,
            "rubric_version": "ohmu-claims-v1",
            "evaluation_sha256": sha256(json_bytes(self.evaluation)),
            "cases_sha256": sha256(self.cases_bytes),
            "manifest_sha256": sha256(json_bytes(self.manifest)),
            "cases": [
                {
                    "id": "unsupported-claim",
                    "claims": [
                        {
                            "group": "facts", "index": 0, "support": "unsupported",
                            "reason": "The quotation establishes 12:00 only.",
                        }
                    ],
                },
                {
                    "id": "conflict",
                    "claims": [
                        {
                            "group": "contradictions", "index": 0, "support": "supported",
                            "reason": "Both logs describe the state at the same time.",
                        }
                    ],
                    "contradiction_handling": "correct",
                    "contradiction_reason": "The answer identifies the difference and attributes each side.",
                },
            ],
        }

    def review(self, labels_bytes=None):
        return review_evaluation(
            json_bytes(self.evaluation),
            self.cases_bytes,
            json_bytes(self.manifest),
            json_bytes(self.snapshot),
            labels_bytes,
        )

    def test_exact_quote_does_not_decide_support_and_conflict_is_separate(self):
        report = self.review(json_bytes(self.labels))
        overall = report["summary"]["overall"]
        self.assertEqual(report["cases"][0]["claims"][0]["support"], "unsupported")
        self.assertEqual(report["cases"][1]["contradiction_handling"], "correct")
        self.assertEqual(overall["answer_support"]["eligible"], 2)
        self.assertEqual(overall["answer_support"]["positive_rate"], 0.5)
        self.assertEqual(overall["contradiction_handling"]["positive_rate"], 1)
        self.assertEqual(overall["answer_support"]["counts"]["unsupported"], 1)
        self.assertEqual(overall["contradiction_handling"]["counts"]["correct"], 1)
        self.assertIsNone(report["summary"]["by_language"]["zh"]["answer_support"]["coverage"])

    def test_missing_and_unresolved_labels_have_no_scored_coverage(self):
        report = self.review()
        self.assertEqual(report["summary"]["overall"]["answer_support"]["counts"]["unscored"], 2)
        self.assertEqual(report["summary"]["overall"]["contradiction_handling"]["coverage"], 0)

        self.labels["cases"] = self.labels["cases"][:1]
        self.labels["cases"][0]["claims"][0]["support"] = "unresolved"
        report = self.review(json_bytes(self.labels))
        support = report["summary"]["overall"]["answer_support"]
        self.assertEqual(support["counts"]["unresolved"], 1)
        self.assertEqual(support["counts"]["unscored"], 1)
        self.assertEqual(support["scored"], 0)
        self.assertIsNone(support["positive_rate"])

    def test_expected_versions_must_be_present_and_stale_versions_absent(self):
        self.assertIs(validate_manifest(self.manifest, self.cases_bytes, self.snapshot), self.manifest)

        self.manifest["cases"][0]["source_versions"] = [self.stale]
        with self.assertRaisesRegex(ValueError, "source version is absent"):
            validate_manifest(self.manifest, self.cases_bytes, self.snapshot)
        self.manifest["cases"][0]["source_versions"] = [self.north]
        self.snapshot["sources"].append(self.stale)
        with self.assertRaisesRegex(ValueError, "stale versions must be absent"):
            validate_manifest(self.manifest, self.cases_bytes, self.snapshot)

    def test_rejects_changed_annotations_snapshot_or_run(self):
        with self.assertRaisesRegex(ValueError, "cases digest mismatch"):
            validate_manifest(self.manifest, self.cases_bytes + b"\n", self.snapshot)

        self.snapshot["pages"] = {}
        with self.assertRaisesRegex(ValueError, "snapshot digest mismatch"):
            self.review()
        self.snapshot.pop("pages")

        self.evaluation["results"][0]["answer"]["facts"][0]["text"] = "The gate was open at 12:00."
        with self.assertRaisesRegex(ValueError, "label input digest mismatch"):
            self.review(json_bytes(self.labels))

    def test_cli_rejects_nonexistent_claim_without_writing_output(self):
        self.labels["cases"][0]["claims"][0]["index"] = 1
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            output = directory / "review.json"
            command = [sys.executable, str(Path(__file__).with_name("evaluation_review.py"))]
            inputs = {
                "evaluation": json_bytes(self.evaluation),
                "cases": self.cases_bytes,
                "manifest": json_bytes(self.manifest),
                "snapshot": json_bytes(self.snapshot),
                "labels": json_bytes(self.labels),
            }
            for name, data in inputs.items():
                path = directory / f"{name}.json"
                path.write_bytes(data)
                command.extend((f"--{name}", str(path)))
            result = subprocess.run([*command, "--output", str(output)], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("unknown or duplicate claim reference", result.stderr)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
