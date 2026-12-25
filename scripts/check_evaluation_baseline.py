#!/usr/bin/env python3
"""Exercise the baseline and human review with a synthetic loopback provider."""

import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Thread
import time

ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ask_fixture(binary, teto, root):
    wiki = root / "wiki"

    def ohmu(*command):
        return json.loads(subprocess.check_output([binary, "--json", *command], timeout=60))["result"]

    ohmu("init", wiki, "--name", "Synthetic baseline")
    sources = []
    for name, value in (("first", "17"), ("second", "21")):
        source = root / f"{name}.md"
        source.write_text(f"# Gauge\n\nThe gauge recorded {value} units.\n", encoding="utf-8")
        record = ohmu("ingest", source, "--wiki", wiki)["record"]
        sources.append({key: record[key] for key in ("source_id", "revision", "artifact")})
    snapshot = ohmu("snapshot", "--wiki", wiki)
    # Expected evidence and scripted reads are independent, so the suite can
    # exercise both incomplete retrieval and incorrect abstention decisions.
    examples = [
        ("unsupported", "What did the gauge record?", "en", "answerable", 1, False, 1),
        ("conflict", "两份 gauge 记录一致吗？", "mixed", "conflicting_sources", 2, False, 2),
        ("stale", "旧版读数可以验证吗？", "zh", "stale_revision", 0, True, 0),
        ("missing", "这个装置的温度是多少？", "zh", "missing_evidence", 0, True, 0),
        ("supported", "第一份记录的读数是多少？", "zh", "answerable", 1, False, 1),
        ("incomplete", "Compare both gauge records.", "en", "conflicting_sources", 2, False, 1),
        ("over-abstain", "What is the first gauge value?", "en", "answerable", 1, False, 0),
        ("over-answer", "gauge 的温度是多少？", "mixed", "missing_evidence", 0, True, 1),
        ("difference", "两份 gauge 读数相差多少？", "mixed", "answerable", 2, False, 2),
    ]
    questions = [row[1] for row in examples]
    cases_path = root / "cases.json"
    annotations = []
    metadata = []
    for case_id, question, language, scenario, expected, abstain, _ in examples:
        annotations.append({"id": case_id, "question": question, "expected_abstain": abstain,
                            "expected_sources": [s["source_id"] for s in sources[:expected]]})
        case = {"id": case_id, "language": language, "scenario": scenario, "source_versions": sources[:expected]}
        if scenario == "stale_revision":
            case["source_versions"] = sources[:1]
            case["stale_source_versions"] = [{**sources[0], "revision": "sha256:" + "0" * 64}]
        metadata.append(case)
    write_json(cases_path, annotations)
    manifest_path = root / "manifest.json"
    manifest = {
        "schema_version": 1, "suite_id": "ohmu-quality-loopback-v2",
        "cases_sha256": digest(cases_path), "snapshot_id": snapshot["id"], "cases": metadata,
    }
    write_json(manifest_path, manifest)

    counter = root / "counter"
    counter.write_text("#!/bin/sh\ncat >/dev/null\nprintf '%s' '{\"input_tokens\":100}'\n")
    counter.chmod(0o700)
    requests = []
    errors = []
    mutate_wiki = False

    class Provider(BaseHTTPRequestHandler):
        def do_POST(self):
            self.connection.settimeout(10)
            try:
                require(self.headers.get("Authorization") is None, "unexpected provider credentials")
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                require(request["reasoning_effort"] == "none", "provider reasoning override missing")
                messages = request["messages"]
                question = next(message["content"] for message in messages if message["role"] == "user")
                index = questions.index(question)
                requests.append(question)
                if mutate_wiki and len(requests) == 1:
                    (wiki / "pages/welcome.md").write_text("# Changed during evaluation\n", encoding="utf-8")
                receipts = [json.loads(item["content"]) for item in messages if item["role"] == "tool"]
                answer = {"facts": [], "synthesis": [], "contradictions": [], "evidence_gaps": []}
                case_id, *_, wanted = examples[index]
                if not receipts and wanted:
                    message = {"content": None, "tool_calls": [
                        {"id": f"read-{position}", "type": "function", "function": {
                            "name": "ohmu_read_source", "arguments": json.dumps(source),
                        }}
                        for position, source in enumerate(sources[:wanted])
                    ]}
                    finish = "tool_calls"
                else:
                    require(len(receipts) == wanted, "wrong receipt count")
                    require(all(receipt["status"] == "succeeded" for receipt in receipts), "source read failed")
                    citations = [{"locator": receipt["output"]["locator"], "quote": receipt["output"]["content"]}
                                 for receipt in receipts]
                    if case_id == "unsupported":
                        answer["facts"] = [{"text": "The gauge recorded 99 units.", "citations": citations}]
                    elif case_id == "conflict":
                        answer["contradictions"] = [{
                            "text": "The first record gives 17 units and the second gives 21 units.",
                            "citations": citations,
                        }]
                    elif case_id in {"supported", "incomplete", "over-answer", "difference"}:
                        text = {"supported": "第一份读数是 17。",
                                "incomplete": "The first record gives 17 units.",
                                "over-answer": "温度为 17 摄氏度。",
                                "difference": "两份读数相差 4 个单位。"}[case_id]
                        group = "synthesis" if case_id == "difference" else "facts"
                        references = [r["output"]["cite"] for r in receipts]
                        require(references == list(range(1, wanted + 1)), "wrong source references")
                        answer[group] = [{"text": text, "citations": references}]
                    elif case_id == "over-abstain":
                        answer["evidence_gaps"] = ["No reading found."]
                    elif case_id == "stale":
                        answer["evidence_gaps"] = ["The requested revision is unavailable."]
                    else:
                        answer["evidence_gaps"] = ["No source gives a temperature."]
                    message = {"content": json.dumps(answer)}
                    finish = "stop"
                body = json.dumps({
                    "choices": [{"message": {"role": "assistant", **message}, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 30},
                }).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except (ValueError, KeyError, RuntimeError, OSError, StopIteration) as error:
                errors.append(str(error))
                self.send_error(400)

        def log_message(self, *_):
            pass

    good = root / "baseline"
    with HTTPServer(("127.0.0.1", 0), Provider) as server:
        config = root / "config.json"
        write_json(config, {
            "endpoint": f"http://127.0.0.1:{server.server_port}/v1/chat/completions",
            "model": "scripted", "model_deployment": "ohmu-synthetic-v1", "token_counter": str(counter),
            "reasoning_effort": "none",
            "context_window": 4096, "output_tokens": 1000, "no_api_key": True,
            "input_usd_per_million": 1, "output_usd_per_million": 2,
        })
        worker = Thread(target=server.serve_forever)
        worker.start()

        def evaluate(output, max_calls=str(12 * len(examples)), max_cost="1"):
            command = [
                sys.executable, ROOT / "scripts/evaluate.py", "--binary", binary,
                "--wiki", wiki, "--config", config, "--cases", cases_path,
                "--manifest", manifest_path, "--teto", teto, "--max-model-calls", max_calls,
                "--max-cost-usd", max_cost, "--output", output, "--run-live",
            ]
            return subprocess.run(command, capture_output=True, text=True, timeout=180,
                                  env={**os.environ, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"})

        try:
            for rejected in (evaluate(root / "no-calls", max_calls=str(12 * len(examples) - 1)),
                             evaluate(root / "no-spend", max_cost="0")):
                require(rejected.returncode != 0 and "reservation exceeds" in rejected.stderr,
                        rejected.stderr)
            require(not requests, "a rejected budget reached the provider")
            result = evaluate(good)
            require(result.returncode == 0, f"{result.stderr}\n{errors}")
            require(read_json(good / "baseline.json")["overall"]["model_calls"] == len(requests),
                    "recorded model calls differ from the provider")
            requests.clear()
            mutate_wiki = True
            aborted = root / "changed"
            result = evaluate(aborted)
            (root / "changed.log").write_text(result.stderr)
            require(result.returncode != 0 and "expected snapshot" in result.stderr, result.stderr)
            require(requests and set(requests) == {questions[0]}, "snapshot mismatch reached provider")
            require(read_json(aborted / "abort.json")["completed_cases"] == 1, "wrong abort boundary")
            require(not (aborted / "evaluation.json").exists(), "aborted run published evaluation")
            require((aborted / "query-0000.jsonl").stat().st_size > 0, "lost completed journal")
        finally:
            server.shutdown()
            worker.join()
    require(not errors, errors)

    evaluation = good / "evaluation.json"
    command = [
        teto / ".venv/bin/teto", "score", "ohmu", "--input", evaluation,
        "--cases", good / "cases.json", "--artifact-id", manifest["suite_id"],
        "--output", root / "rescore.json",
    ]
    subprocess.run(command, check=True, timeout=20)
    require((root / "rescore.json").read_bytes() == (good / "score.json").read_bytes(),
            "saved evidence did not reproduce the score")
    scores = {case["id"]: case["scores"] for case in read_json(good / "score.json")["cases"]}
    for case in ("unsupported", "conflict", "supported", "incomplete", "over-answer", "difference"):
        require(scores[case]["quote_verification"]["status"] == "pass", scores[case])
    for case in ("stale", "missing"):
        require(scores[case]["abstention"]["status"] == "pass", scores[case])

    require(scores["incomplete"]["expected_source_recall"]["value"] == 0.5, "partial recall lost")
    require(scores["difference"]["expected_source_recall"]["value"] == 1, "multi-source recall lost")
    for case in ("over-abstain", "over-answer"):
        require(scores[case]["abstention"]["status"] == "fail", scores[case])

    labels_path = root / "labels.json"
    write_json(labels_path, {
        "schema_version": 1, "rubric_version": "ohmu-claims-v1",
        "evaluation_sha256": digest(evaluation), "cases_sha256": digest(cases_path),
        "manifest_sha256": digest(manifest_path), "snapshot_sha256": digest(good / "snapshot.json"),
        "cases": [
            {"id": "supported", "claims": [{"group": "facts", "index": 0, "support": "supported",
                                           "reason": "The first record states 17 units."}]},
            {"id": "difference", "claims": [{"group": "synthesis", "index": 0, "support": "supported",
                                            "reason": "The two readings differ by 21 minus 17."}]},
            {"id": "incomplete", "claims": [{"group": "facts", "index": 0, "support": "supported",
                                            "reason": "The first record states 17 units."}],
             "contradiction_handling": "incorrect", "contradiction_reason": "The second reading is omitted."},
            {"id": "over-answer", "claims": [{"group": "facts", "index": 0, "support": "unsupported",
                                             "reason": "The record gives no temperature scale."}]},
            {"id": "unsupported", "claims": [{"group": "facts", "index": 0, "support": "unsupported",
                                            "reason": "The cited record gives 17 units, not 99."}]},
            {"id": "conflict", "claims": [{"group": "contradictions", "index": 0, "support": "supported",
                                          "reason": "Both quoted records support their attributed value."}],
             "contradiction_handling": "correct", "contradiction_reason": "The claim preserves both readings."},
        ],
    })
    review = [
        sys.executable, ROOT / "scripts/evaluation_review.py", "--evaluation", evaluation,
        "--cases", good / "cases.json", "--manifest", good / "manifest.json",
        "--snapshot", good / "snapshot.json",
    ]
    pending = root / "pending-review.json"
    report = root / "review.json"
    subprocess.run([*review, "--output", pending], check=True, timeout=20)
    subprocess.run([*review, "--labels", labels_path, "--output", report], check=True, timeout=20)
    pending_cases = {case["id"]: case for case in read_json(pending)["cases"]}
    reviewed_cases = {case["id"]: case for case in read_json(report)["cases"]}
    require(pending_cases["conflict"]["contradiction_handling"] == "unscored", "missing label was scored")
    require(reviewed_cases["unsupported"]["claims"][0]["support"] == "unsupported", "unsupported claim passed")
    require(reviewed_cases["conflict"]["contradiction_handling"] == "correct", "conflict label was lost")
    comparison = root / "comparison.json"
    subprocess.run([
        sys.executable, ROOT / "scripts/compare_evaluations.py", "--before", good, "--after", good,
        "--after-labels", labels_path, "--output", comparison, "--teto", teto,
    ], check=True, timeout=60)
    replay = read_json(comparison)
    require(replay["after"]["review"] == read_json(report), "review changed during replay")
    require(replay["before"]["structural"]["overall"]["outcomes"]["abstained"] == 3,
            "wrong accepted abstention count")
    overall = replay["after"]["review"]["summary"]["overall"]
    require(overall["answer_support"]["positive_rate"] == 4 / 6, "incorrect support rate")
    require(overall["contradiction_handling"]["positive_rate"] == 0.5, "incorrect conflict rate")
    print(f"Baseline and independent-review checks passed. See {root}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--teto", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir()
    started = time.monotonic()
    try:
        ask_fixture(args.binary.resolve(strict=True), args.teto.resolve(strict=True), root)
    finally:
        (root / "elapsed-seconds.txt").write_text(f"{time.monotonic() - started:.6f}\n")


if __name__ == "__main__":
    main()
