#!/usr/bin/env python3
"""Run the pinned Nausicaa fixture and check repeatable Teto scoring."""

import argparse
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True, help="Pinned Nausicaa fixture script")
    parser.add_argument("--ohmu", type=Path, required=True, help="Ohmu producer checkout")
    parser.add_argument("--binary", type=Path, required=True, help="Built Ohmu CLI")
    parser.add_argument("--teto", type=Path, required=True, help="Pinned Teto CLI")
    parser.add_argument("--output", type=Path, required=True, help="New evidence directory")
    args = parser.parse_args()

    output = args.output.resolve()
    output.mkdir()
    fixture_output = output / "fixture"
    fixture_log = output / "fixture.log"
    started = time.monotonic()
    try:
        with fixture_log.open("w", encoding="utf-8") as log:
            result = subprocess.run(
                [
                    sys.executable, args.fixture.resolve(),
                    "--ohmu", args.ohmu.resolve(),
                    "--binary", args.binary.resolve(),
                    "--teto", args.teto.resolve(),
                    "--output", fixture_output,
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
    finally:
        elapsed = time.monotonic() - started
        (output / "elapsed-seconds.txt").write_text(f"{elapsed:.6f}\n", encoding="utf-8")
    if result.returncode:
        raise SystemExit(f"Evidence fixture exited {result.returncode}. See {fixture_log}.")

    score = fixture_output / "score.json"
    rescore = output / "rescore.json"
    subprocess.run(
        [
            args.teto.resolve(), "score", "ohmu",
            "--input", fixture_output / "producer/evaluation.json",
            "--cases", fixture_output / "cases.json",
            "--artifact-id", "ohmu-loopback-v1",
            "--output", rescore,
        ],
        check=True,
        timeout=20,
    )
    if score.read_bytes() != rescore.read_bytes():
        raise SystemExit(f"Teto rescoring changed the report. Compare {score} and {rescore}.")
    print(f"Evidence fixture and byte-identical rescoring passed. See {output}.")


if __name__ == "__main__":
    main()
