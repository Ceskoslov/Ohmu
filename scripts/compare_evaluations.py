#!/usr/bin/env python3
"""Re-score completed runs offline and compare outcomes on identical evidence."""

import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from evaluate import CLAIM_GROUPS, TETO_REVISION, pinned_scorer, summarize, write_json
from evaluation_review import require, review_evaluation

OUTCOMES = ("answered", "abstained", "answer_schema", "citation_span_mismatch",
            "input_budget", "invalid_read_reference", "other_rejection")
INPUTS = ("snapshot_id", "snapshot_sha256", "cases_sha256", "manifest_sha256")
PINS = ("suite_id", *INPUTS,
        "teto_revision", "token_counter_sha256")


def outcome(result):
    if result["accepted"]:
        return "abstained" if result["abstained"] else "answered"
    reason = result["reason"] or ""
    if reason.startswith("model request failed: final request exceeds input token budget"):
        return "input_budget"
    if reason.startswith("source/catalog error: citation quote does not match"):
        return "citation_span_mismatch"
    if reason == "invalid source read reference":
        return "invalid_read_reference"
    if reason.startswith(("answer schema:", "invalid type:", "missing field ", "unknown field ", "duplicate field ",
                          "expected ", "EOF while parsing", "each claim requires ",
                          "answer must contain ", "invalid evidence gap")):
        return "answer_schema"
    return "other_rejection"


def replay(root, scorer, labels=None):
    def read(name):
        return (root / f"{name}.json").read_bytes()

    require(not (root / "abort.json").exists(), "cannot compare an aborted run")
    run = json.loads(read("run"))
    evaluation = json.loads(read("evaluation"))
    manifest = json.loads(read("manifest"))
    review = review_evaluation(read("evaluation"), read("cases"), read("manifest"), read("snapshot"),
                               labels.read_bytes() if labels else None)
    require(run["suite_id"] == manifest["suite_id"] and run["teto_revision"] == TETO_REVISION
            and all(run[key] == review[key] for key in INPUTS), "run provenance mismatch")
    require(run["model_deployment"] == evaluation["config"]["model_deployment"],
            "deployment differs from saved configuration")
    results = evaluation["results"]
    require([r["id"] for r in results] == [c["id"] for c in json.loads(read("cases"))],
            "result order differs from case order")
    for index, result in enumerate(results):
        if result["accepted"]:
            abstained = not any(result["answer"][key] for key in CLAIM_GROUPS)
            require(result["abstained"] is abstained, "abstention differs from accepted claims")
        report = json.loads(read(f"query-{index:04}.acceptance"))
        require(report["snapshot"] == result["snapshot_id"] == run["snapshot_id"]
                and all(report[key] == result[key] for key in ("accepted", "partial", "reason", "usage", "elapsed_ms"))
                and (report["answer"] or {}) == result["answer"], "durable acceptance mismatch")
    with TemporaryDirectory() as temp:
        output = Path(temp) / "score.json"
        subprocess.run([scorer, "score", "ohmu", "--input", root / "evaluation.json",
                        "--cases", root / "cases.json", "--artifact-id", run["suite_id"],
                        "--output", output], check=True, timeout=20, stdout=subprocess.DEVNULL)
        require(output.read_bytes() == read("score"), "offline score differs from saved score")
    structural = summarize(results, json.loads(read("score")), manifest)
    require(structural == json.loads(read("baseline")), "saved aggregate mismatch")
    outcomes = {r["id"]: outcome(r) for r in results}
    metadata = {case["id"]: case for case in manifest["cases"]}

    def counts(ids):
        totals = Counter(outcomes[key] for key in ids)
        return {key: totals[key] for key in OUTCOMES}

    structural["overall"]["outcomes"] = counts(outcomes)
    for field in ("language", "scenario"):
        for value, group in structural[f"by_{field}"].items():
            group["outcomes"] = counts(k for k in outcomes if metadata[k][field] == value)
    config = evaluation["config"]
    return {"run": run, "settings": {k: config.get(k) for k in
            ("model", "reasoning_effort", "context_window", "output_tokens")},
            "outcomes": outcomes, "structural": structural, "review": review}


def compare(before, after, *, new_baseline=False):
    pins = [k for k in PINS if not (new_baseline and k == "token_counter_sha256")]
    require(all(before["run"][k] == after["run"][k] for k in pins), "comparison pins differ")
    require(before["settings"] == after["settings"], "model or context settings differ")
    same_deployment = before["run"]["model_deployment"] == after["run"]["model_deployment"]
    require(new_baseline or same_deployment, "changed deployment requires --new-baseline")
    return {"schema_version": 1, "before": before, "after": after, "new_baseline": new_baseline,
            "same_deployment_label": same_deployment,
            "transitions": [{"id": key, "before": value, "after": after["outcomes"][key]}
                            for key, value in before["outcomes"].items()]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("before", "after", "teto", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--before-labels", type=Path)
    parser.add_argument("--after-labels", type=Path)
    parser.add_argument("--new-baseline", action="store_true",
                        help="Allow a different deployment and token counter for descriptive comparison")
    args = parser.parse_args()
    scorer = pinned_scorer(args.teto)
    write_json(args.output, compare(replay(args.before, scorer, args.before_labels),
                                    replay(args.after, scorer, args.after_labels),
                                    new_baseline=args.new_baseline))


if __name__ == "__main__":
    main()
