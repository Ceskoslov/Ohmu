#!/usr/bin/env python3
"""Run an opt-in Ohmu evaluation and save evidence for offline scoring."""

import argparse
from collections import Counter
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path
import subprocess
import time
from urllib.parse import urlsplit

from evaluation_review import validate_manifest

ROOT = Path(__file__).resolve().parents[1]
TETO_REVISION = "07049447b71f27b23f86438d517cce2990a58dd0"
MODEL_OPTIONS = ("endpoint", "model", "token_counter", "context_window", "output_tokens")
PRICE_FIELDS = ("input_usd_per_million", "output_usd_per_million")
CLAIM_GROUPS = ("facts", "synthesis", "contradictions")
MODEL_CALLS_PER_QUESTION = 12
WORKFLOW_DEADLINE_MS = 120_000
QUERY_TIMEOUT = 150


def write_json(path, value):
    with path.open("x", encoding="utf-8") as output:
        json.dump(value, output, indent=2, ensure_ascii=False, allow_nan=False)
        output.write("\n")


def file_sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def decimal_amount(value):
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0:
        raise ValueError("prices and cost limit must be finite and nonnegative")
    return amount


def estimated_cost(usage, prices):
    return sum(
        Decimal(usage[key]) * price
        for key, price in zip(("input_tokens", "output_tokens"), prices, strict=True)
    ) / 1_000_000


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / "target/release/ohmu")
    parser.add_argument("--wiki", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True, help="Provider/model/counter/budget JSON; no keys")
    parser.add_argument("--cases", type=Path, required=True, help="Original Teto-compatible annotations")
    parser.add_argument("--output", type=Path, required=True, help="New evaluation directory")
    parser.add_argument("--run-live", action="store_true", required=True,
                        help="Explicitly authorize sending questions and Wiki evidence to the configured provider")
    parser.add_argument("--max-requests", type=int, default=20, help="Maximum number of questions")
    parser.add_argument("--manifest", type=Path, help="Pinned corpus and quality-review manifest")
    parser.add_argument("--teto", type=Path, help="Pinned Teto checkout with locked .venv")
    parser.add_argument("--max-model-calls", type=int, help="Total model-call budget with --manifest")
    parser.add_argument("--max-cost-usd", type=Decimal, help="Estimated cost budget with --manifest")
    args = parser.parse_args()
    baseline_options = (args.teto, args.max_model_calls, args.max_cost_usd)
    if args.manifest and any(value is None for value in baseline_options):
        parser.error("--manifest requires --teto, --max-model-calls, and --max-cost-usd")
    if not args.manifest and any(value is not None for value in baseline_options):
        parser.error("the baseline options require --manifest")
    return args


def load_inputs(args):
    config = json.loads(args.config.read_bytes())
    allowed = {
        *MODEL_OPTIONS, *PRICE_FIELDS, "key_env", "no_api_key", "model_deployment", "reasoning_effort",
    }
    if not isinstance(config, dict) or set(config) - allowed or not set(MODEL_OPTIONS) <= config.keys():
        raise ValueError("invalid configuration fields; store API keys only in the environment")
    cases_bytes = args.cases.read_bytes()
    cases = json.loads(cases_bytes)
    if not isinstance(cases, list) or not 1 <= len(cases) <= args.max_requests:
        raise ValueError("case count outside explicit evaluation budget")
    if len({case["id"] for case in cases}) != len(cases):
        raise ValueError("duplicate case IDs")
    return config, cases_bytes, cases


def pinned_scorer(checkout):
    teto_root = checkout.resolve(strict=True)
    git = ["git", "-C", teto_root]
    revision = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True, timeout=10).strip()
    if revision != TETO_REVISION or subprocess.check_output(
        [*git, "status", "--porcelain", "--untracked-files=no"], timeout=10,
    ):
        raise ValueError(f"expected clean Teto checkout at {TETO_REVISION}")
    return (teto_root / ".venv/bin/teto").resolve(strict=True)


def prepare_baseline(args, config, cases_bytes, case_count):
    if not isinstance(config.get("model_deployment"), str) or not config["model_deployment"].strip():
        raise ValueError("baseline configuration requires a pinned model_deployment identifier")
    endpoint = urlsplit(config["endpoint"])
    if endpoint.scheme not in {"http", "https"} or not endpoint.hostname or endpoint.username is not None:
        raise ValueError("baseline endpoint must be an HTTP(S) URL without embedded credentials")
    if not set(PRICE_FIELDS) <= config.keys():
        raise ValueError("baseline configuration requires both token prices, including for zero-price providers")
    prices = tuple(decimal_amount(config[field]) for field in PRICE_FIELDS)
    max_cost = decimal_amount(args.max_cost_usd)
    window, output = config["context_window"], config["output_tokens"]
    if type(window) is not int or type(output) is not int or not 0 < output < window <= 2**64 - 1:
        raise ValueError("baseline requires 0 < output_tokens < context_window")
    reserved_calls = MODEL_CALLS_PER_QUESTION * case_count
    reserved_cost = reserved_calls * estimated_cost(
        {"input_tokens": window - output, "output_tokens": output}, prices,
    )
    if reserved_calls > args.max_model_calls or reserved_cost > max_cost:
        raise ValueError("worst-case model-call or estimated cost reservation exceeds the run budget")

    scorer = pinned_scorer(args.teto)
    manifest_bytes = args.manifest.read_bytes()
    manifest = json.loads(manifest_bytes)
    snapshot = json.loads(subprocess.check_output(
        [args.binary, "--json", "snapshot", "--wiki", args.wiki], timeout=60,
    ))["result"]
    validate_manifest(manifest, cases_bytes, snapshot)
    counter = Path(config["token_counter"])
    if not counter.is_absolute():
        raise ValueError("baseline token counter path must be absolute")
    provenance = {
        "schema_version": 1,
        "suite_id": manifest["suite_id"],
        "snapshot_id": snapshot["id"],
        "cases_sha256": hashlib.sha256(cases_bytes).hexdigest(),
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "producer_sha256": file_sha256(args.binary),
        "evaluator_sha256": file_sha256(Path(__file__)),
        "teto_revision": TETO_REVISION,
        "token_counter_sha256": file_sha256(counter),
        "model_deployment": config["model_deployment"],
        "budget": {
            "max_questions": args.max_requests,
            "max_model_calls": args.max_model_calls,
            "max_estimated_cost_usd": str(max_cost),
            "reserved_model_calls": reserved_calls,
            "reserved_estimated_cost_usd": str(reserved_cost),
            "model_calls_per_question": MODEL_CALLS_PER_QUESTION,
            "workflow_deadline_ms": WORKFLOW_DEADLINE_MS,
            "subprocess_timeout_seconds": QUERY_TIMEOUT,
        },
    }
    return scorer, manifest_bytes, manifest, snapshot, provenance


def evaluate_case(args, config, case, index, snapshot_id):
    events = args.output / f"query-{index:04}.jsonl"
    command = [
        args.binary, "--json", "ask", case["question"], "--wiki", args.wiki, "--events", events,
    ]
    for key in MODEL_OPTIONS:
        command += ["--" + key.replace("_", "-"), str(config[key])]
    if "reasoning_effort" in config:
        command += ["--reasoning-effort", config["reasoning_effort"]]
    command += ["--no-api-key"] if config.get("no_api_key") else [
        "--key-env", config.get("key_env", "OHMU_API_KEY"),
    ]
    if snapshot_id is not None:
        command += ["--expected-snapshot", snapshot_id]
    started = time.monotonic()
    process = subprocess.run(command, text=True, capture_output=True, timeout=QUERY_TIMEOUT)
    wall_ms = round((time.monotonic() - started) * 1000)
    if process.returncode:
        raise ValueError(f'Case {case["id"]} failed; existing journals are retained. {process.stderr.strip()}')
    report = json.loads(process.stdout)["result"]
    answer = report.get("answer") or {}
    citations = [citation for group in CLAIM_GROUPS for claim in answer.get(group, [])
                 for citation in claim["citations"]]
    found = {citation["locator"]["source_id"] for citation in citations}
    expected = set(case.get("expected_sources", []))
    usage = report["usage"]
    cost = None
    if set(PRICE_FIELDS) <= config.keys():
        prices = tuple(decimal_amount(config[field]) for field in PRICE_FIELDS)
        cost = float(estimated_cost(usage, prices))
    result = {
        "id": case["id"], "accepted": report["accepted"], "partial": report["partial"],
        "elapsed_ms": report["elapsed_ms"], "quote_checks_passed": report["accepted"],
        "cited_sources": sorted(found),
        "expected_source_recall": len(found & expected) / len(expected) if expected else None,
        "abstained": not any(answer.get(group) for group in CLAIM_GROUPS),
        "expected_abstain": case.get("expected_abstain"),
        "usage": usage, "estimated_cost_usd": cost, "human_answer_support": None,
        "human_contradiction_handling": None, "answer": answer, "reason": report["reason"],
    }
    if snapshot_id is not None:
        acceptance = json.loads(events.with_suffix(".acceptance.json").read_bytes())
        if report != acceptance or report["snapshot"] != snapshot_id:
            raise ValueError("workflow snapshot or durable acceptance differs")
        with events.open(encoding="utf-8") as journal:
            calls = sum(json.loads(line)["event"]["type"] == "model_request_started" for line in journal)
        if not 1 <= calls <= MODEL_CALLS_PER_QUESTION:
            raise ValueError("workflow journal is missing model starts or exceeds its model-call bound")
        result.update(
            snapshot_id=snapshot_id, wall_ms=wall_ms, model_calls=calls,
            timed_out=not report["accepted"] and report["elapsed_ms"] >= WORKFLOW_DEADLINE_MS,
        )
    return result


def summarize(results, score_report, manifest):
    scored = {case["id"]: case["scores"] for case in score_report["cases"]}
    metadata = {case["id"]: case for case in manifest["cases"]}

    def report(cases):
        elapsed = sorted(case["wall_ms"] for case in cases)
        metrics = {}
        for metric in score_report["scorers"]:
            scores = [scored[case["id"]][metric] for case in cases]
            counts = Counter(score["status"] for score in scores)
            values = [score["value"] for score in scores if score["value"] is not None]
            metrics[metric] = {
                "counts": {status: counts[status] for status in ("pass", "fail", "unscored", "error")},
                "mean": sum(values) / len(values) if values else None,
            }
        return {
            "cases": len(cases), "metrics": metrics,
            "wall_ms_p50": elapsed[math.ceil(0.50 * len(elapsed)) - 1],
            "wall_ms_p95": elapsed[math.ceil(0.95 * len(elapsed)) - 1],
            "workflow_deadlines": sum(case["timed_out"] for case in cases),
            "model_calls": sum(case["model_calls"] for case in cases),
            "usage": {key: sum(case["usage"][key] for case in cases)
                      for key in ("input_tokens", "output_tokens")},
            "estimated_cost_usd": math.fsum(case["estimated_cost_usd"] for case in cases),
        }

    summary = {"schema_version": 1, "overall": report(results)}
    for dimension in ("language", "scenario"):
        groups = {}
        for case in results:
            groups.setdefault(metadata[case["id"]][dimension], []).append(case)
        summary[f"by_{dimension}"] = {name: report(cases) for name, cases in sorted(groups.items())}
    return summary


def run(args):
    config, cases_bytes, cases = load_inputs(args)
    args.binary = args.binary.resolve(strict=True)
    args.wiki = args.wiki.resolve(strict=True)
    baseline = prepare_baseline(args, config, cases_bytes, len(cases)) if args.manifest else None
    args.output.mkdir(mode=0o700)
    results = []
    case_id = None
    try:
        provenance = None
        if baseline:
            scorer, manifest_bytes, manifest, snapshot, provenance = baseline
            (args.output / "cases.json").write_bytes(cases_bytes)
            (args.output / "manifest.json").write_bytes(manifest_bytes)
            snapshot_path = args.output / "snapshot.json"
            write_json(snapshot_path, snapshot)
            provenance["snapshot_sha256"] = file_sha256(snapshot_path)
            write_json(args.output / "run.json", provenance)
            prices = tuple(decimal_amount(config[field]) for field in PRICE_FIELDS)
            used_calls = 0
            used_cost = Decimal(0)
        snapshot_id = provenance["snapshot_id"] if provenance else None
        for index, case in enumerate(cases):
            case_id = case["id"]
            result = evaluate_case(args, config, case, index, snapshot_id)
            results.append(result)
            if baseline:
                used_calls += result["model_calls"]
                used_cost += estimated_cost(result["usage"], prices)
                if used_calls > args.max_model_calls or used_cost > args.max_cost_usd:
                    raise ValueError("observed model calls or estimated cost exceeded the run budget")
        case_id = None
        summary = {
            "schema_version": 1, "config": config,
            "cases_sha256": hashlib.sha256(cases_bytes).hexdigest(), "results": results,
            "semantic_quality": "Requires independent human review; quote identity is not entailment.",
        }
        staged = args.output / ".evaluation.tmp"
        if baseline:
            summary.update(
                snapshot_id=snapshot_id, snapshot_sha256=provenance["snapshot_sha256"],
                manifest_sha256=provenance["manifest_sha256"],
            )
        write_json(staged, summary)
        if baseline:
            score_path = args.output / "score.json"
            subprocess.run([
                scorer, "score", "ohmu", "--input", staged, "--cases", args.output / "cases.json",
                "--artifact-id", provenance["suite_id"], "--output", score_path,
            ], check=True, timeout=20)
            score = json.loads(score_path.read_bytes())
            write_json(args.output / "baseline.json", summarize(results, score, manifest))
        staged.rename(args.output / "evaluation.json")
    except (OSError, ValueError, KeyError, ArithmeticError, subprocess.SubprocessError) as error:
        if baseline:
            write_json(args.output / "abort.json", {
                "schema_version": 1, "completed_cases": len(results), "case_id": case_id,
                "error_type": type(error).__name__,
                "subprocess_timeout": isinstance(error, subprocess.TimeoutExpired),
            })
        if isinstance(error, subprocess.TimeoutExpired):
            name = f"Case {case_id}" if case_id else "Baseline"
            raise ValueError(f"{name} timed out; partial evidence is retained") from None
        raise
    print(f'Wrote {args.output / "evaluation.json"}; review semantic claims independently.')


def main():
    try:
        run(parse_args())
    except (OSError, ValueError, KeyError, ArithmeticError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
