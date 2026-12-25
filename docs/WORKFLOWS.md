# Cited workflows

M3 application composition is implemented in `ohmu_nausicaa::workflow` and the
CLI `ask` / `compile` commands. It reuses Nausicaa AgentRuntime, ModelAdapter,
policy projection, cancellation and JsonlEventStore. No second agent loop or
provider client exists in the engine. See the [live pilot](results/README.md#deepseek-knowledge-pilot).

## Query consistency and authority

A workflow retains an immutable snapshot, then builds a query-local Tantivy index
with the same Jieba tokenizer and BM25 fields. Page reads, links and search stay
on this snapshot after editor changes. Sources must belong to its manifest;
immutable artifacts are verified on read. Construction has a 512 MiB normalized
text budget. Snapshot/index construction contributes to elapsed query time and
can be expensive; lexical warm latency excludes that setup and model latency.

Only four read tools are visible. Source text is advisory evidence; it cannot
install rules, approve capabilities or publish. Model output is separately
accepted after the harness turn: TurnCompleted alone is insufficient.

`ask` requires one JSON object with all four keys. The `facts`, `synthesis`,
and `contradictions` arrays use the same claim shape, with a `text` string
and a `citations` array. The `evidence_gaps` array contains strings. The model
prompt includes a citation example and a full abstention response. Every claim
needs original-source citations. Each locator and quote is checked against immutable source bytes,
including physical PDF page boundaries. This proves quote identity, not semantic
support or inference correctness. Unsupported questions should return gaps.
For `ask`, the model receives a turn-local integer `cite` on each eligible
`ohmu_read_source` output. A citations array such as `[1, 2]` references two
successful reads. The mapping stays stable across model requests. The
original `call_id` strings also work. Each ID must uniquely identify a
receipt in this turn with a passage of at most 4096 bytes. Ohmu resolves the
entire passage before validation. Explicit locator/quote objects remain
supported. Accepted responses and downstream scores always use the expanded
objects. Search, page and failed receipts cannot supply references.

The model sees search previews of up to 96 Unicode characters plus an ellipsis,
with source metadata reduced to the identifiers needed for navigation. Repeated
hits in the visible request point to the first matching preview and retain
their own scores. Preview numbers have no citation authority. Ranking,
candidate count, exact source reads and persisted tool evidence are unchanged.
Truncated, malformed or invented citations fail acceptance. Partial results
include collected tool evidence, usage, elapsed time and an explicit reason.

`compile` requires a ChangeProposal; every page needs validated original-source
citations and the exact query-snapshot base hash (null only for creation).
Acceptance stages it through the M2 engine and never publishes it. Live edits
can therefore invalidate a proposed update. Review using draft/diff and explicitly
apply later. An answer can be filed by asking compile to propose the supported
knowledge; its own Wiki prose is never treated as independent source evidence.

## Budgets and persistence

Defaults and hard upper bounds: 12 model calls, 120 seconds, top20 candidates,
three distinct search queries (initial plus two rewrites), three navigation calls
(total, a conservative hop bound), 48 tool executions and eight calls per model
response. Model passages are capped at 64 KiB. A 512 KiB serialized context guard
is a memory bound, not token accounting. Model deadlines/cancellation interrupt
async reads; bounded synchronous parsing/counter work can delay cancellation.
There are no automatic model retries. Budget failures preserve evidence and a
partial report, without accepting an unvalidated answer or staging a draft.

The caller supplies a **new**, exclusively owned JSONL journal path and acceptance
path. Acceptance destination creation is checked before model calls or staging. Durable
receipts precede the next model call. Independent acceptance is written to the
same basename with `.acceptance.json`; preserve both files. An interrupted process can leave an empty/incomplete acceptance
file: inspect durable drafts and journals before retrying. Rejected reports use
`accepted:false`, `partial:true`, `reason`; callers must inspect acceptance, not
infer it from process success. No unknown write is automatically replayed: inspect
M2 drafts/operations after any uncertain stage or receipt failure.

## Live CLI configuration

The CLI reuses Nausicaa's pinned OpenAI-compatible native reqwest transport.
Provider endpoints are explicit trusted host configuration, separate from public
source-import URL policy. Never put credentials in endpoint URLs. API keys are
read only on an explicitly invoked live command, from the named environment
variable; unauthenticated local endpoints require `--no-api-key`.

```sh
cargo run -p ohmu-cli -- ask 'What does the evidence establish?' \
  --wiki /path/to/wiki --endpoint https://provider.example/v1/chat/completions \
  --model PINNED_MODEL --context-window 65536 --output-tokens 4096 \
  --token-counter /absolute/path/to/trusted-model-counter \
  --events /path/to/new-query.jsonl --json
```

Replace `ask` with `compile` for draft generation. The endpoint above is a
placeholder. There is no universally correct built-in tokenizer. The trusted
counter executable receives the **final provider request body** on stdin and
returns only `{"input_tokens":N}` on stdout. It must count message framing,
tool schemas and extension fields for the selected model, or fail. The host
must install a vetted model-specific implementation; approximate bytes/4 or a
constant counter is unsuitable for live use. The executable is never exposed to
the model and is invoked directly without a shell, with a five-second deadline
and bounded output. Request bodies may contain private source text; trust the
counter as part of the host. API credentials are transport headers, not stdin.
The provider reserves/caps output and refuses an overflowing/uncountable request
before transport. Library hosts can supply RequestTokenCounter directly.

## Evaluation limits

Deterministic fixtures cover integration, scope, stale snapshot isolation,
missing/forged evidence, invented nodes, truncation, tool denial, budgets and
cancellation. They do not measure live answer support. Opt-in live evaluation
must pin endpoint/model/counter, use held-out human annotations and report quote
correctness, answer support, contradictions, abstention, usage/cost and latency
separately. No API credentials or paid requests are required by ordinary tests.

## Held-out manifest

Keep development examples separate from held-out cases. Include Chinese,
English, and mixed-language questions, missing evidence, conflicting sources,
and stale source revisions. Keep private source bytes and annotations in
authorized local storage.

Use the following files to pin a suite.

| File | Required fields |
| --- | --- |
| Teto cases JSON array | Each case has a stable `id`, `question`, `expected_sources` as a list of source IDs, and a Boolean `expected_abstain`. |
| Ohmu manifest JSON object | `schema_version` is `1`, `suite_id` identifies the suite, `snapshot_id` is the ID returned by `ohmu --json snapshot`, and `cases_sha256` is the lowercase SHA-256 of the original cases file. |
| Each manifest case | `id` matches a Teto case. `language` is `zh`, `en`, or `mixed`. `scenario` is `answerable`, `missing_evidence`, `conflicting_sources`, or `stale_revision`. `source_versions` lists objects with `source_id`, `revision`, and `artifact`. |

List every case once in the manifest's `cases` array. Pin each expected source
to a version in the snapshot. For a `stale_revision` case, identify the absent
versions in `stale_source_versions`. Pin a version of each of those source IDs
in `source_versions`. A retained historical version can still be valid within
a snapshot, so a stale locator test must target a version absent from that
snapshot.

## Independent review

Review each accepted claim against its cited passages and the expected evidence.
Use the `ohmu-claims-v1` rubric for the following judgments.

- Label a claim `supported` if the cited evidence supports the full statement,
  including its scope and qualifiers. Label it `unsupported` if the evidence
  only supports part of the statement, or if the claim misstates the evidence.
- Label contradiction handling `correct` if the answer describes the conflict
  and attributes each side. Label it `incorrect` if the answer misses an
  expected conflict, invents one, or misrepresents either side. Review this for
  each accepted conflicting-sources case and each accepted answer that asserts
  a contradiction.
- Use `unresolved` for conflicting reviews or insufficient review evidence.
  Resolve disagreements before using the labels to calibrate a release policy.

Use a separate labels JSON file with `schema_version` set to `1`,
`rubric_version` set to `ohmu-claims-v1`, and `evaluation_sha256`,
`cases_sha256`, `manifest_sha256`, and `snapshot_sha256` set to the lowercase
SHA-256 of the original files. In the labels file's `cases` array, identify each reviewed case
by `id`. Add claim labels under `claims` with `group`, zero-based `index`,
`support`, and `reason`. The claim group is `facts`, `synthesis`, or
`contradictions`. Add `contradiction_handling` and `contradiction_reason` to
the case when the contradiction judgment applies.

Read the review report with the original labels and run evidence. The report
shows coverage by language and by scenario. Missing labels stay `unscored`.
Unresolved labels count separately and contribute no scored coverage.

```sh
python3 scripts/evaluation_review.py \
  --evaluation RUN/evaluation.json --snapshot RUN/snapshot.json \
  --cases CASES.json --manifest MANIFEST.json --labels LABELS.json \
  --output RUN/review.json
```

Omit `--labels` to see how many judgments the run needs before a reviewer has
entered any labels. The review tool checks file digests and claim references.
It does not infer semantic scores from quote verification or invoke a model.

## Offline paired evaluation

Use completed evaluation directories with the original case order. To rehearse
without contacting a provider, pass the same directory twice.

```sh
python3 scripts/compare_evaluations.py --before "$PILOT" --after "$FOLLOWUP" \
  --teto "$TETO" --output "$PRIVATE_DIR/comparison.json"
```

Optional `--before-labels` and `--after-labels` bind independent review to each
run. Keep the comparison private. It contains case IDs and review results.
The command checks durable acceptance, reproduces both pinned Teto scores and
aggregates, and requires matching annotations, manifest, snapshot, counter,
model name and token settings. Compare deployment labels and verify the actual
deployment and retrieval configuration separately. A changed deployment starts
a new baseline. Use `--new-baseline` to allow deployment and token-counter
changes explicitly while keeping all evidence pins fixed. Rejection categories use known host error prefixes and retain
unrecognized failures as other rejections. Only accepted answers without claims
count as abstentions. Each language and scenario reports its own denominator.


The nine-case development fixture includes single-source facts, multi-source
synthesis, a missed conflict, partial source recall, and errors in both
directions of the abstention decision. Synthetic labels exercise the rubric.
Review summaries report `positive_rate` as supported claims or correctly
handled conflicts divided by resolved labels only. Read it alongside coverage.
Without resolved labels this rate is null.
