# Packaging and compatibility

Ohmu targets Unix: Linux/WSL and macOS. Native Windows is unsupported. Rust 1.98.0
and the committed Cargo.lock are the build baseline. There is no crates.io or
GitHub Release publication implied by a successful source commit.

## Artifact gate

The Ubuntu 24.04 `package` job runs after the Ubuntu `verify` job passes. It
builds a native release executable, packages it with `scripts/package.py`,
extracts the archive and runs version/init/read smoke checks. Archive names
include the actual rustc host triple.
Actions artifacts include tar.gz plus SHA-256 files. Creating public release tags
or uploading a GitHub Release is a separate action.

```sh
cargo build -p ohmu-cli --release --locked --offline
python3 scripts/package.py --binary target/release/ohmu
```

The script refuses an existing archive. Extract into a user-owned directory and
place `bin/ohmu` on PATH. Linux GNU artifacts use their runner's glibc baseline;
no static/musl or arbitrary-old-distribution promise is made. Build from source
on unsupported libc combinations. Model credentials and Wiki data are never
packaged. BUILD.json records revision, toolchain, target and dirty status; release
artifacts should have dirty=false. Source files and reproducible lockfile are
included alongside the binary.

THIRD-PARTY.json inventories every locked dependency, conservatively including
development and non-host platform packages. License texts and notices are copied
from their downloaded package roots or Git workspace ancestors. Packages that
omit standalone license files retain their complete published source, README,
manifest and file notices under sources/; no copyright text is invented. The
inventory identifies every fallback and original source URL. Dependencies retain their original licenses;
Ohmu's MIT OR Apache-2.0 grant does not relicense them. HTML-related MPL-2.0
components are unmodified; their source archive URLs and exact versions are
included. Cargo.lock retains registry checksums and the harness Git revision.
This is a provenance/notice bundle, not legal advice or an automated compliance
certification.

## Supported harness matrix

| Role | Revision | Evidence |
| --- | --- | --- |
| Pinned Git core and provider | a2ab5b365cfb29bedd48d29b69951510ae5d1ef5 | Workspace tests, workflow/native-provider fixture |
| Local consumer core and provider | Same revision | `check_local_host.py --with-provider`; single local core/provider |
| Latest explicitly checked remote HEAD (2026-10-29) | Same revision | `git ls-remote` matched; no untested upgrade or floating branch |

The probe uses an independent temporary consuming workspace. Git-source packages
are patched to the selected local Nausicaa checkout at the consumer root. It does
not edit either repository or Ohmu's lockfile. Run without `--with-provider` for
the minimal read adapter; use it for model composition. Root-level patches must
cover optional provider packages too when a host uses both dependency sources.

## On-disk compatibility

| Format | Supported versions | Behavior |
| --- | --- | --- |
| Config / API | 1 | Unknown config fails without rewrite |
| Source manifests / parser artifacts | 1 | Old Markdown optional-field omission retained; immutable checksums verified |
| Derived source/page catalog | 1 → 2, 2 | Additive migration; rebuild from authority |
| Draft / operation / state database | 1 | Preserve SQL, never delete through reindex |
| Snapshot / backup manifest | 1 | Hash-check and refuse unknown versions/unsafe paths |

No released version is silently reinterpreted. Tests cover the catalog migration,
legacy Markdown bytes, future-version rejection and SQL-inclusive backup recovery.
The historical producer probe additionally builds isolated Git archives of S0,
Markdown M1, complete M1 and M2, creates real data with their CLI, and reads,
reindexes and (for M2) restores it with the current binary:

```sh
cargo build -p ohmu-cli --locked --offline
python3 scripts/check_legacy.py
```

This requires repository history and cached historical dependencies. Each probe
uses a separate Wiki and build target; original repositories remain unchanged.
It complements the fixture suite rather than replacing its failure injection.

## Evaluation before deployment

See [SCALE](SCALE.md) for lexical behavior. To establish a live knowledge baseline,
prepare the [held-out manifest](WORKFLOWS.md#held-out-manifest) and a local provider
configuration. Use an absolute path to a trusted token counter. Record the API
endpoint, model alias, deployment identifier, input and output token prices,
window, and output limit. Use `key_env` to name the credential environment
variable. Where supported, use `reasoning_effort` to pin the provider's mode.

```sh
uv sync --directory ../Teto --locked --python 3.13.12
python3 scripts/evaluate.py --run-live \
  --wiki /path/to/wiki --config /path/to/provider.json \
  --cases /path/to/cases.json --manifest /path/to/manifest.json \
  --teto ../Teto --output /path/to/new-run \
  --max-requests 8 --max-model-calls 96 --max-cost-usd 0.40
```

Use the Teto revision from the [offline evidence workflow](../.github/workflows/ohmu-evidence.yml).
The evaluator reserves up to 12 model calls per question and estimates a
worst-case cost using the configured token window and prices. It refuses a run
whose reservation exceeds the stated budget. The run records observed calls and
provider-reported usage. Cost estimates can differ from provider billing.

Ohmu checks the expected snapshot inside the workflow before any model request.
The provider receives the questions and evidence returned by retrieval tools.
The original annotations, manifest, journals, and acceptance reports stay in
the local evidence directory. Treat `evaluation.json` as the completion marker.
A failed case leaves diagnostic artifacts without that marker. Use `score.json`
for the repeatable Teto score and `baseline.json` for metrics, coverage, wall
time, and usage by language and scenario.

Score the saved artifact again with `teto score ohmu`, using the archived
`cases.json` and the suite ID as the artifact ID. Record support and contradiction
judgments using the [independent review protocol](WORKFLOWS.md#independent-review).
Use reviewed baselines to propose release thresholds. The regular CI job uses a
loopback provider and synthetic cases.
