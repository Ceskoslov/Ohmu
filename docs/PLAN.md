# Implementation plan

## Goal, scope and delivery

Build a local-first, single-user, vectorless LLM wiki for roughly 10,000 mixed
Chinese/English sources. Ingest Markdown, static web articles and text-based
PDFs; compile persistent linked knowledge; answer with source evidence. Markdown
remains editable content authority. All model-authored content is staged for
explicit review and apply.

The initial delivery was **S0: complete design plus a runnable scaffold**.
M1–M4 delivered the local wiki. M5 plans an evaluation path for changes to
retrieval, prompts, and model configuration. The initial scaffold was local-only.
The user subsequently created [the Ohmu remote](https://github.com/Ceskoslov/Ohmu) and authorized staged
implementation and synchronization to `origin/main`.
README is bilingual with language switch links; other documents are English.

Out of v1: embeddings of any kind, vector databases/search, model training, OCR,
Office, JavaScript rendering, crawling, web UI, multi-user authorization,
distributed workers, MCP server and automatic publication. These omissions do
not prevent future provider-neutral interfaces.

## Architecture and selected stack

See [ARCHITECTURE](ARCHITECTURE.md) for data and recovery semantics,
[ADR](ADR.md) for tradeoffs, and [NAUSICAA](NAUSICAA.md) for integration.

| Boundary | Implementation | Introduction |
| --- | --- | --- |
| Domain | `ohmu-core`: validated IDs, snapshots, versioned config; later sources/locators/changesets | S0 onward |
| Engine | `ohmu-engine`: bounded filesystem reads; later parsing, storage, retrieval and publication | S0 onward |
| Harness adapter | `ohmu-nausicaa`: Nausicaa Tool implementations; no second agent loop | S0 onward |
| Application | `ohmu-cli`: clap/TOML/JSON, later trusted runtime composition | S0 onward |
| Content | Markdown + SHA-256-addressed source artifacts | S0 / M1 |
| Metadata/workflows | bundled SQLite via rusqlite; migrations and backups | M1 / M2 |
| Retrieval | Tantivy BM25 + jieba-rs tokenizer + explicit tree/link navigation | M1 / M3 |
| Parsing | pulldown-cmark; reqwest + dom_smoothie; pdf-extract | M1 |
| Model execution | Nausicaa ModelAdapter and optional existing native reqwest provider on Tokio | M3 |

Use Rust 2024 and pinned Rust 1.98.0. Ohmu uses [the Unlicense](../LICENSE). Commit Cargo.lock.
Declare heavyweight dependencies only when implementing their milestone. New
crate versions must pass locked compilation, license review and stage fixtures;
an online latest-version label is not compatibility evidence.

## S0 — design and integration scaffold

**Status: implemented; validation evidence in [VALIDATION](VALIDATION.md).**

Deliver portable manifests, four crates, contribution rules, architecture,
decisions, this roadmap, reproducible validation and CI. Implement:

- `ohmu init <new-directory> [--name <name>]`: create versioned config, page/raw/
  internal directories and an editable welcome page, refusing existing targets.
- `ohmu doctor [--wiki <directory>]`: read-only config/layout checks; no credentials.
- `ohmu read <page-id> [--wiki <directory>]`: bounded UTF-8 content and SHA-256 revision.
- Global `--json`: v1 envelopes; runtime failures use stderr and exit 1; clap
  usage/unknown commands use its normal exit 2. Do not register planned commands.
- `ohmu_read` tool with an exact root/ID/revision canonical action, cancellation,
  explicit policy grant and persisted receipts through the host runtime.
- A credential-free scripted example using JsonlEventStore, and a temporary local
  consumer check that unifies harness dependency sources without editing either repo.

Exit: CLI smoke and filesystem/adapter tests pass; receipt visible on disk before
next model call; hidden fabricated calls denied; changed page/scope refused;
fmt, strict Clippy, tests and rustdoc pass; local links resolve; pinned Git and
local-path consumer both compile with one harness core. Create the initial local
commit only after checks, without a remote or a Nausicaa source change.

## M1 — sources, deterministic structure and lexical retrieval

**Status: implemented. Depends on S0.**

- Completed: validated source IDs/revisions/locators, deterministic Markdown
  heading trees, immutable raw/parser artifacts and provenance sidecars.
- Completed: SQLite v1 source catalog, duplicate parse reuse, source listing,
  UTF-8 source pagination and catalog rebuild. See [SOURCES](SOURCES.md).
- Completed: local HTML article extraction/heading trees and PDF physical-page
  text extraction, normalized artifact provenance and parser diagnostics.
- Completed: public HTTP(S) imports with per-hop destination validation, page
  metadata/aliases/links, Jieba/Tantivy BM25, incremental indexing, generation
  checks, pagination and explicitly granted Nausicaa query tools.
- Evidence: 45 tests cover the M1 exit matrix; see [RETRIEVAL](RETRIEVAL.md).

1. Add versioned SourceId/SourceRevision, SourceLocator and DocumentNode domain
   types. Track source bytes, parser version, text artifact hash and physical pages.
2. Introduce SQLite catalog migrations and content-addressed raw/normalized
   artifact storage. Importing identical bytes must reuse parse artifacts while
   retaining distinct provenance records. Changed content creates a new revision.
3. Implement Markdown/static HTML/text PDF parsers and explicit limits from the
   architecture. Return parse diagnostics for broken encodings, empty PDFs,
   unsupported/encrypted documents and unreliable extraction; never create a
   successful empty source silently. Validate redirect destinations on URL imports.
4. Implement page frontmatter reconciliation, stable IDs, aliases, Markdown
   links, orphan/dangling link reports and incoming/outgoing relation lookup.
5. Add Tantivy fields/tokenization and index-generation tracking. Separate source
   and published Wiki collections. Provide incremental updates and complete
   rebuild from authoritative files; reject stale revision hits.
6. Add `ingest`, `search`, `reindex` and source/page read pagination CLI operations;
   expose `ohmu_search`/`ohmu_neighbors` only after their engines exist.

Exit fixtures: Chinese, English, mixed identifiers, aliases, Unicode titles,
duplicate imports, changed URL/PDF revisions, multi-page documents, absent
headings, image-only PDFs, failed fetches, redirect limits and external edits.
After deleting derived catalogs/indexes, published-content search can be rebuilt
without model calls or losing raw provenance. Draft/recovery state is never
included in a destructive rebuild command.

## M2 — knowledge drafts, publication and recovery

**Status: implemented. Depends on M1.**

See [PUBLICATION](PUBLICATION.md) for the implemented contract and recovery limits.

1. Specify versioned Draft/ChangeSet/ApplyOperation formats and SQL migrations.
   Use full proposed page bytes and expected prior hashes rather than model-
   generated shell or unrestricted filesystem patches.
2. Provide validated `ohmu_stage` and draft CLI list/show/diff commands. Models may
   propose creations/updates, citations, related concepts and contradiction notes.
   The engine enforces page IDs, target scope, citations and link consistency.
3. Implement query manifest snapshots and external-edit reconciliation. Retain
   immutable page snapshots for active reads and publication recovery.
4. Implement the writer lock, durable operation journal, staging/backups, fsync
   phases and explicit `apply`/`recover`. Freeze changeset digest plus base
   manifest for approval. Repeated operation IDs reconcile rather than duplicate.
5. Provide deterministic `lint` checks and versioned backup/restore commands.
   Never equate a structural lint pass with validated semantic truth.

Exit: one source can produce a reviewable multi-page change with citations;
published pages remain unchanged until apply. Inject a failure before and after
each write/journal phase, restart, and prove recoverability or explicit conflict.
Test stale approval, concurrent writers, partial index updates, external edits,
missing/corrupt backups and unknown harness receipt reconciliation. User-edited
bytes must not be silently discarded. Rollback uses recorded bytes, not an LLM.

## M3 — Nausicaa-powered synthesis and cited answers

**Status: implementation complete; deterministic acceptance verified. Live evaluation is opt-in. See M6 for measured scope. Depends on M1 and M2.**

See [WORKFLOWS](WORKFLOWS.md) for executable contracts and evidence limits.

1. Compose the existing AgentRuntime and ModelAdapter in the application; reuse
   provider configuration and native async transport instead of implementing a
   provider client in the engine. Configure secrets in the host environment.
2. Provide distinct read and maintenance capabilities; publication requires the
   host's exact-action approval. Store imported source text as advisory evidence,
   never as AGENTS.md rules or execution policy.
3. Use bounded search, navigation, read, stage and apply tools. Create an `ask`
   workflow and a draft-generation workflow; neither automatically publishes.
4. Default budgets: top 20 candidates, at most three navigation hops and two
   query rewrites, 12 model calls and 120 seconds per query. Enforce model-call
   and deadline limits in the host; use Nausicaa cancellation. Require a configured
   provider window/output budget with a supported token counter for live models;
   do not advertise character caps as token accounting. No automatic retries in v1.
5. Validate answer citations and separate facts, synthesis, contradictions and
   evidence gaps. Return partial results on exhausted budgets. Answer-to-Wiki
   writes create a draft with provenance rather than feeding unsupported claims
   back into the corpus as independent sources.

Exit: deterministic fixtures cover evidence selection, missing evidence,
contradictions, invented node IDs, prompt injection, cancellation, budgets and
truncation. Opt-in live evaluation uses pinned model/configuration and a held-out
human-annotated question set. Report citation correctness, answer support, cost,
latency and abstention separately. Scripted fixtures establish integration only.

## M4 — scale, packaging and compatibility

**Status: implemented and locally verified. Depends on M3.**

The reproducible 10,000-source run, measured live-query optimization, historical
producer compatibility and native packaging are implemented. See [SCALE](SCALE.md)
and [RELEASE](RELEASE.md). The disclosed 6-core WSL host passes the numeric warm
latency target; the exact 8-core reference host, storage-cold runs and live model
quality remain unmeasured. Hosted Linux artifacts are gated on the Ubuntu verification job. The
published workflow records the result.

Create a reproducible 10,000-source mixed-language corpus manifest with document
size distribution and a published hardware profile. Measure ingest/index/rebuild
time, peak RSS, disk usage, warm/cold lexical query P50/P95 and separate model
latencies. Initial performance gate: warm top-20 lexical search P95 ≤ 250 ms on
an 8-core, 16 GiB RAM, local SSD Linux host, with index size/data distribution
recorded. This target is unmeasured, not a current claim; a failed gate requires
a measured optimization or an explicit revised ADR before release.

Exercise backup/restore and migration from every released on-disk version. Verify
Nausicaa's pinned revision and the latest explicitly supported revision in a
consumer compatibility matrix; upgrades are intentional PRs, not floating branches.
Package installable Linux CLI artifacts after the Ubuntu verification job
passes. Native Windows support, team services and an MCP server remain separate
decisions.

## M5. Evidence for knowledge quality

**Status: M5-A and M5-B pass locally and in hosted CI. M5-C has a recorded live
pilot. M5-D passed local qualification and hosted CI for the named candidate.**
Release calibration remains open. Depends on M3 and M4.

Land an Ohmu-owned offline regression check (M5-A), then a held-out review
protocol (M5-B), then an opt-in live baseline (M5-C). Candidate runtime
qualification (M5-D) can branch from trunk independently. A pin bump is a
separate decision after qualification. Treat M5-C and any pin bump as
review gates for the first provider run and the released runtime change,
respectively.

| PR | Starts after | Files or directories |
| --- | --- | --- |
| M5-A. Offline producer check | Trunk | `scripts/`, `.github/workflows/`, [VALIDATION](VALIDATION.md) |
| M5-B. Held-out review protocol | M5-A | `scripts/`, public or synthetic fixtures, [WORKFLOWS](WORKFLOWS.md) |
| M5-C. Live baseline | M5-B and an approved dataset, provider, and budget | `scripts/evaluate.py`, evaluation scripts, [RELEASE](RELEASE.md), aggregate [results](results/README.md) |
| M5-D. Runtime candidate qualification | Trunk | [NAUSICAA](NAUSICAA.md), [VALIDATION](VALIDATION.md), candidate workflow or probe if needed |

### Evidence and ownership

Nausicaa's evidence job exercises Ohmu `9df7166` with Teto `0704944`.
A local run of the fixture from Nausicaa `ba6ead8` against those revisions
accepted an exact citation and an abstention, rejected a forged locator, and
refused changed, incomplete, missing, or unreadable artifacts. The job in
Nausicaa pins the producer. M5-A tests the Ohmu commit under review.
[Nausicaa evidence job](https://github.com/Ceskoslov/Nausicaa/blob/ba6ead800f709514f09ee7bee9701e42fe0d097a/.github/workflows/teto.yml).

Ohmu owns source revisions, snapshot and locator validation, workflow acceptance,
and publication reconciliation. Nausicaa owns tool policy, exact prepared
actions, cancellation, and runtime receipts. Teto scores saved evidence and owns
evaluation policy. Teto v0.4 can accept completed evidence through its Jobs API.
Use its pinned CLI for M5. A Teto verdict grants no publication authority.
[Ohmu integration contract](NAUSICAA.md) ·
[Teto roadmap](https://github.com/Ceskoslov/Teto/blob/07049447b71f27b23f86438d517cce2990a58dd0/ROADMAP.md).

### M5-A. Check the Ohmu producer on each change

- [x] Run the pinned Nausicaa loopback fixture against the current Ohmu
  binary through `scripts/evaluate.py`. Score its `evaluation.json` with
  pinned `teto score ohmu` and the original annotations.
- [x] Check the report contents. Require the exact citation to pass,
  the forged locator to fail acceptance, and the valid abstention to pass
  with quote verification unscored. Reject a changed annotation digest or
  missing case. Reject a partial artifact from an aborted producer, and keep
  its completed journals. The Teto CLI can exit zero after reporting a failed
  case, so its exit status alone cannot gate this job.
- [x] Run the real CLI and scorer offline without credentials, using a loopback
  provider. Score the same saved inputs twice and compare bytes. Record the
  pinned producer fixture's wall time on the same runner before switching to
  the current producer. Fail if any case exceeds the evaluator's 150-second
  subprocess timeout.
- [x] Inspect the hosted archive for the synthetic source, snapshot ID,
  journals, acceptance reports, score, and revision pins. The
  [hosted evidence run](https://github.com/Ceskoslov/Ohmu/actions/runs/46824235302)
  passed both producer checks. See [validation](VALIDATION.md#m5-a-offline-producer-evidence).

### M5-B. Define held-out evidence and independent review

- [x] Version a corpus and question manifest with stable case IDs, source
  revision IDs, expected abstention, and language and scenario labels.
  Include Chinese, English, and mixed-language questions, plus missing
  evidence, conflicting sources, and stale revisions. Keep development examples
  out of the held-out set. Keep private source bytes and labels in authorized
  local storage.
- [x] Define claim-level human review against the cited passages and expected
  evidence. Record answer support and contradiction handling separately, with a
  rubric revision and an explicit unresolved state. Resolve disagreements
  before using labels to calibrate a policy. Report label coverage for each
  slice. Keep reviewed labels with their original case and run digests.
- [x] Test digest mismatches, stale revisions, and missing labels. Drive
  `ask` against a synthetic snapshot with both an exact quote that fails to
  support its claim and a correctly attributed contradiction. Verify that human
  review can distinguish them and that missing labels stay unscored.
- [x] Check the hosted step timings for M5-A and M5-B on the same runner.
  Both completed within the existing 25-minute job limit. The annotation
  check runs outside the query path.

### M5-C. Record the first opt-in live baseline

- [x] Pin the snapshot, annotations, producer, scorer, model deployment, token
  counter, and request and estimated cost budgets. Check the snapshot inside
  `ask` before dispatch. Verify that a mixed-snapshot or aborted run retains
  evidence without a completed evaluation, and that scoring can be repeated
  offline.
- [x] Report host acceptance, quote verification, expected-source recall, and
  abstention by slice. Track P50/P95 wall time, workflow deadlines, usage, and
  cost with documented prices separately from lexical search timing.
- [x] Retain the first approved provider baseline. The [DeepSeek pilot](results/README.md#deepseek-knowledge-pilot)
  completed all eight cases. Every answer failed host acceptance, so there were
  no accepted claims to review. The conflict case remains unscored.
- [ ] Record independent human answer support and contradiction handling once
  a follow-up run has eligible claims.
- [ ] Use the retained baseline to propose comparison thresholds. Keep semantic
  metrics observational until the labels and baseline support a release gate.
  Before using `teto gate`, agree on a versioned Suite Run export with Teto and
  verify that the export preserves annotations, coverage, and verdicts.

### M5-D. Qualify one Nausicaa candidate

- [x] Run the [candidate compatibility check](NAUSICAA.md#candidate-compatibility)
  on Nausicaa `ba6ead800f709514f09ee7bee9701e42fe0d097a` alongside the
  locked Git baseline. Verify one core and one native provider, then exercise
  the loopback CLI, hidden apply denial, stale approval, and persisted receipts
  before the next model call.
- [x] Reopen journals from the supported producer without changing their
  bytes. Interrupt an approved publication, reconcile it by Ohmu operation ID,
  and verify that restart never repeats an uncertain write. Record revisions
  and toolchain beside the results. [Local qualification](NAUSICAA.md#m5-d-qualification).
- [x] Confirm the candidate completes within the hosted 20-minute CI job.
  [Hosted qualification](NAUSICAA.md#m5-d-qualification).
- [ ] Propose a separate manifest and lockfile update only when a named Ohmu
  workflow or maintenance requirement needs it. Run the full Rust and local-host
  checks in [VALIDATION](VALIDATION.md) before recording a new supported pin.

## M6. Answer reliability and release evidence

The eight-case DeepSeek pilot found four schema failures, two invalid exact
quotes, and two local input-budget rejections. The revised prompt spells out
claim shape, citation fields, and abstention, and the loopback workflow passes
with the existing output contract. Hosted candidate qualification and the
independent Linux package check are complete.
[Live pilot](results/README.md#deepseek-knowledge-pilot) ·
[Linux package validation](VALIDATION.md#hosted-linux-package-validation).

### M6-A. Rehearse the follow-up offline

**Status: rehearsed locally.** The [offline comparison](WORKFLOWS.md#offline-paired-evaluation)
reproduced the original eight-case score byte for byte with the pinned Teto CLI.
The original top-20 retrieval setup yielded four schema failures, two quote
mismatches and two input-budget rejections, with zero eligible claims.
Loopback tests separately cover accepted abstentions and reviewed claims.

Prepare a comparison using the original case IDs, snapshot, annotations, and
retrieval configuration. Replay saved or synthetic evidence through the
existing scoring and review paths. Verify that schema failures, invalid
citations, input-budget rejections, and abstentions have distinct counts,
with denominators by language and scenario. Retain the configuration and
check that cases without eligible claims remain unscored for human review.
Use this rehearsal to verify the comparison procedure before a provider run.

### M6-B. Re-run the eight cases with an approved budget

**Status: completed as a [new baseline](results/README.md#deepseek-flash-1214-baseline).**
The provider changed deployments. Five answers passed acceptance and three
were rejected. Independent semantic review remains open.

Run the revised prompt on the same snapshot and cases with fixed retrieval
settings. Record the provider deployment, counter revision, request limit,
cost ceiling, usage, and deadline outcomes. Compare the per-case outcome and
slice counts with the pilot. If the original provider deployment cannot be
reproduced, describe the run as a new baseline and record the differences.

### M6-C. Review accepted claims and decide on a gate

Use the M5 rubric to review support and contradiction handling, retain label
provenance, and report coverage by language and scenario. Use those results to
choose the next prompt or retrieval change. Keep semantic metrics observational
until enough reviewed evidence supports calibration. If a release decision
needs a gate, agree on a versioned export with Teto and verify that its reports
preserve annotations, coverage, and verdicts.

### Release and integration work when needed

| Trigger | Acceptance |
| --- | --- |
| A release needs the M4 lexical latency claim | Repeat warm and storage-cold trials on the reference hardware. Record the corpus and environment, and report lexical latency and model latency separately. |
| An Ohmu workflow or maintenance requirement needs a Nausicaa update | Qualify the named candidate with the current release as baseline. Preserve the prior journals and publication reconciliation. Update the manifest and lockfile in a separate change after the checks pass. |
| A named evaluation consumer needs asynchronous delivery | Verify idempotent submission and authorized artifact retrieval before adopting Teto Jobs. The pinned Teto CLI remains sufficient for local rescoring. |

Ohmu owns publication recovery and the underlying review evidence. Nausicaa owns
the runtime journal and tool authority. Teto owns calibration and evaluation
policy. [Nausicaa roadmap](https://github.com/Ceskoslov/Nausicaa/blob/main/ROADMAP.md) ·
[Teto roadmap](https://github.com/Ceskoslov/Teto/blob/master/ROADMAP.md).

## Acceptance, rollout and maintenance

Each milestone ships with its fixtures and updates implemented/planned status.
Default tests require no model credentials, network service or process sandbox.
Network parser fixtures use local test servers, with explicit test-only allowance
for loopback URLs. Live evaluation is opt-in and cannot gate ordinary development.

M2 recovery has passed and explicit publication is exposed. Introduce
format migrations explicitly, retain backups, and fail closed on unknown versions.
Record operation IDs, content revisions, parser/tokenizer versions, durations and
model usage in local diagnostics; do not log credentials. Keep source content in
user-owned storage, with no telemetry service by default.
