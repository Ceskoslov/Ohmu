#!/usr/bin/env python3
"""Validate a held-out manifest and report independent human review coverage."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re


LANGUAGES = ("zh", "en", "mixed")
SCENARIOS = ("answerable", "missing_evidence", "conflicting_sources", "stale_revision")
CLAIM_GROUPS = ("facts", "synthesis", "contradictions")
SUPPORT = ("supported", "unsupported")
CONTRADICTION = ("correct", "incorrect")
RUBRIC_VERSION = "ohmu-claims-v1"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def version_one(value, name):
    require(
        isinstance(value, dict) and type(value.get("schema_version")) is int
        and value["schema_version"] == 1,
        f"unsupported {name} schema version",
    )


def identifier(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def digest(value, prefix):
    return isinstance(value, str) and re.fullmatch(prefix + "[0-9a-f]{64}", value)


def cases_by_id(rows, name):
    require(isinstance(rows, list), f"{name} cases must be a list")
    cases = {}
    for case in rows:
        require(isinstance(case, dict) and identifier(case.get("id")), f"invalid {name} case ID")
        case_id = case["id"]
        require(case_id not in cases, f"duplicate {name} case ID: {case_id}")
        cases[case_id] = case
    return cases


def source_versions(rows, name):
    require(isinstance(rows, list), f"{name} must be a list")
    versions = set()
    for source in rows:
        require(
            isinstance(source, dict) and digest(source.get("source_id"), "src-")
            and digest(source.get("revision"), "sha256:")
            and digest(source.get("artifact"), "sha256:"),
            f"invalid source version in {name}",
        )
        version = (source["source_id"], source["revision"], source["artifact"])
        require(version not in versions, f"duplicate source version in {name}")
        versions.add(version)
    return versions


def validate_manifest(manifest, cases_bytes, snapshot):
    """Verify annotations and source versions against the pinned Ohmu snapshot."""
    version_one(manifest, "manifest")
    version_one(snapshot, "snapshot")
    require(identifier(manifest.get("suite_id")), "invalid suite ID")
    require(
        digest(manifest.get("snapshot_id"), "sha256:") and manifest["snapshot_id"] == snapshot.get("id"),
        "manifest snapshot ID does not match the Ohmu snapshot",
    )
    require(manifest.get("cases_sha256") == sha256(cases_bytes), "manifest cases digest mismatch")
    annotations = cases_by_id(json.loads(cases_bytes.decode("utf-8")), "annotation")
    cases = cases_by_id(manifest.get("cases"), "manifest")
    require(
        annotations and cases.keys() == annotations.keys(),
        "manifest and annotation case IDs must match",
    )
    snapshot_versions = source_versions(snapshot.get("sources"), "snapshot sources")

    for case_id, case in cases.items():
        annotation = annotations[case_id]
        require(identifier(annotation.get("question")), f"{case_id}: invalid question")
        require(type(annotation.get("expected_abstain")) is bool, f"{case_id}: specify expected_abstain")
        expected = annotation.get("expected_sources")
        require(
            isinstance(expected, list) and all(digest(source, "src-") for source in expected),
            f"{case_id}: invalid expected_sources",
        )
        require(len(set(expected)) == len(expected), f"{case_id}: duplicate expected source")
        require(case.get("language") in LANGUAGES, f"{case_id}: invalid language")
        scenario = case.get("scenario")
        require(scenario in SCENARIOS, f"{case_id}: invalid scenario")
        pinned = source_versions(case.get("source_versions"), f"{case_id} source_versions")
        require(pinned <= snapshot_versions, f"{case_id}: source version is absent from the pinned snapshot")
        pinned_ids = {version[0] for version in pinned}
        require(set(expected) <= pinned_ids, f"{case_id}: expected source is missing a pinned version")

        if scenario == "stale_revision":
            stale = source_versions(
                case.get("stale_source_versions"), f"{case_id} stale_source_versions"
            )
            require(
                stale and not stale.intersection(snapshot_versions),
                f"{case_id}: stale versions must be absent from the snapshot",
            )
            require(
                {version[0] for version in stale} <= pinned_ids,
                f"{case_id}: stale source is missing a pinned version",
            )
        elif "stale_source_versions" in case:
            raise ValueError(f"{case_id}: stale versions require a stale_revision case")
    return manifest


def claim_keys(result):
    if not result["accepted"]:
        return set()
    answer = result.get("answer")
    require(isinstance(answer, dict), f"{result['id']}: missing accepted answer")
    keys = set()
    for group in CLAIM_GROUPS:
        claims = answer.get(group)
        require(isinstance(claims, list), f"{result['id']}: invalid {group} claim list")
        keys.update((group, index) for index in range(len(claims)))
    return keys


def case_review(case, result, labels):
    case_id = case["id"]
    require(type(result.get("accepted")) is bool, f"{case_id}: missing acceptance verdict")
    keys = claim_keys(result)
    annotations = {}
    claim_labels = labels.get("claims", [])
    require(isinstance(claim_labels, list), f"{case_id}: claims labels must be a list")
    for label in claim_labels:
        require(isinstance(label, dict), f"{case_id}: invalid claim label")
        group = label.get("group")
        index = label.get("index")
        require(group in CLAIM_GROUPS and type(index) is int, f"{case_id}: invalid claim reference")
        key = (group, index)
        require(key in keys and key not in annotations, f"{case_id}: unknown or duplicate claim reference")
        require(label.get("support") in (*SUPPORT, "unresolved"), f"{case_id}: invalid support label")
        require(identifier(label.get("reason")), f"{case_id}: provide a support reason")
        annotations[key] = label["support"]

    claims = [
        {"group": group, "index": index, "support": annotations.get((group, index), "unscored")}
        for group, index in sorted(keys)
    ]
    conflict = case["scenario"] == "conflicting_sources" or any(
        group == "contradictions" for group, _ in keys
    )
    contradiction = "unscored" if conflict else None
    if "contradiction_handling" in labels or "contradiction_reason" in labels:
        require(conflict and result["accepted"], f"{case_id}: contradiction label has no eligible answer")
        contradiction = labels.get("contradiction_handling")
        require(contradiction in (*CONTRADICTION, "unresolved"), f"{case_id}: invalid contradiction label")
        require(identifier(labels.get("contradiction_reason")), f"{case_id}: provide a contradiction reason")
    return {
        "id": case_id,
        "language": case["language"],
        "scenario": case["scenario"],
        "claims": claims,
        "contradiction_handling": contradiction,
    }


def coverage(statuses, resolved_statuses):
    counts = Counter(statuses)
    eligible = counts.total()
    scored = sum(counts[status] for status in resolved_statuses)
    return {
        "eligible": eligible,
        "scored": scored,
        "coverage": scored / eligible if eligible else None,
        "positive_rate": counts[resolved_statuses[0]] / scored if scored else None,
        "counts": {status: counts[status] for status in (*resolved_statuses, "unresolved", "unscored")},
    }


def summarize(cases):
    return {
        "answer_support": coverage(
            (claim["support"] for case in cases for claim in case["claims"]), SUPPORT
        ),
        "contradiction_handling": coverage(
            (case["contradiction_handling"] for case in cases if case["contradiction_handling"] is not None),
            CONTRADICTION,
        ),
    }


def review_evaluation(evaluation_bytes, cases_bytes, manifest_bytes, snapshot_bytes, labels_bytes=None):
    evaluation = json.loads(evaluation_bytes.decode("utf-8"))
    manifest = json.loads(manifest_bytes.decode("utf-8"))
    snapshot = json.loads(snapshot_bytes.decode("utf-8"))
    validate_manifest(manifest, cases_bytes, snapshot)
    version_one(evaluation, "evaluation")
    digests = {
        "cases_sha256": sha256(cases_bytes),
        "manifest_sha256": sha256(manifest_bytes),
    }
    require(evaluation.get("snapshot_id") == snapshot["id"], "evaluation snapshot ID mismatch")
    require(
        all(evaluation.get(key) == data for key, data in digests.items()),
        "evaluation input digest mismatch",
    )
    snapshot_digest = sha256(snapshot_bytes)
    require(
        evaluation.get("snapshot_sha256") == snapshot_digest,
        "evaluation snapshot digest mismatch",
    )
    digests["evaluation_sha256"] = sha256(evaluation_bytes)
    cases = cases_by_id(manifest["cases"], "manifest")
    results = cases_by_id(evaluation.get("results"), "evaluation")
    require(cases.keys() == results.keys(), "evaluation and manifest case IDs must match")

    annotations = {}
    if labels_bytes is not None:
        labels = json.loads(labels_bytes.decode("utf-8"))
        version_one(labels, "labels")
        require(labels.get("rubric_version") == RUBRIC_VERSION, "unsupported rubric version")
        require(all(labels.get(key) == data for key, data in digests.items()), "label input digest mismatch")
        annotations = cases_by_id(labels.get("cases"), "label")
        require(annotations.keys() <= cases.keys(), "labels contain an unknown case")

    reviews = [
        case_review(case, results[case_id], annotations.get(case_id, {}))
        for case_id, case in cases.items()
    ]
    slices = {"overall": summarize(reviews)}
    for field, values in (("language", LANGUAGES), ("scenario", SCENARIOS)):
        slices[f"by_{field}"] = {
            value: summarize([case for case in reviews if case[field] == value]) for value in values
        }
    return {
        "schema_version": 1,
        "rubric_version": RUBRIC_VERSION,
        **digests,
        "snapshot_id": snapshot["id"],
        "snapshot_sha256": snapshot_digest,
        "labels_sha256": sha256(labels_bytes) if labels_bytes is not None else None,
        "cases": reviews,
        "summary": slices,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("evaluation", "cases", "manifest", "snapshot", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--labels", type=Path)
    args = parser.parse_args()
    try:
        report = review_evaluation(
            args.evaluation.read_bytes(),
            args.cases.read_bytes(),
            args.manifest.read_bytes(),
            args.snapshot.read_bytes(),
            args.labels.read_bytes() if args.labels else None,
        )
        with args.output.open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2, ensure_ascii=False)
            output.write("\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{parser.prog}: {error}\n")


if __name__ == "__main__":
    main()
