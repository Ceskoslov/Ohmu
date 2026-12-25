# Recorded evidence

- [10,000-source measurement](scale-10000.json): optimized strict live and frozen queries, setup, distributions and disclosed hardware.
- [Original full-parse baseline](scale-10000-baseline.json): same generated corpus before ADR-010.
- [Historical producers](legacy.json): real archived CLI producers read/reindexed by the current reader; M2 backup/state round trip.

Results were captured from the implementation working tree based on the recorded
commit. `dirty:true` is intentional provenance, not a claim that a different
commit was tested. The generator and implementation are committed alongside these
reports. Generated input data, Wiki files, API credentials and model journals are
not committed. Reproduce using the scripts in [SCALE](../SCALE.md) and
[RELEASE](../RELEASE.md). Storage-cold results are absent.

## DeepSeek knowledge pilot

On 2026-11-30, the first provider baseline used eight synthetic Kiteglass
Station questions in Chinese, English, and mixed language. The run used
`deepseek-flash` in non-thinking mode. DeepSeek documented the alias as serving
DeepSeek-V4.1-Flash-1017 at run time. The alias can change. The local counter used
the matching published encoder and tokenizer plus a 256-token request margin.
[DeepSeek pricing and deployment](https://api-docs.deepseek.com/quick_start/pricing/) ·
[DeepSeek model and tokenizer](https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1017/tree/08c8657f02291e11b6f6b63e0e16014f8e748518).

Ohmu accepted zero of eight answers. Four failed the answer schema, two failed
exact quote verification at the cited byte ranges, and two hit the local input
budget before a later model request. Every case has a durable acceptance report.
Teto left quote verification, source recall, and abstention unscored for all
eight rejected answers. The independent review found no eligible accepted
claims. The conflict case remains unscored.

The complete run recorded 27 model-request starts, including the two local
budget rejections, with zero workflow deadlines. Observed CLI wall time was
8.09 seconds at P50 and 14.74 seconds at P95. The configured estimate was
US$0.03488 using the published peak uncached prices. The run budget was
96 model calls and US$0.40 in estimated cost. These are observations from one
small synthetic run. They support diagnosis of the local workflow and do not
calibrate a release gate. [Aggregate results](knowledge-deepseek-2026-11-30.json).

## DeepSeek Flash 1214 baseline

On 2026-12-25, Ohmu `cab1c86` ran all eight original Kiteglass cases with
the same annotations, snapshot, top-20 retrieval, 8,192-token window and
1,536-token output reservation. The [provider](https://api-docs.deepseek.com/quick_start/pricing/)
had moved `deepseek-flash` to V4.1-Flash-1214. We used the corresponding
[encoder and tokenizer](https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1214/tree/1589ebaad349c28fa53ee02584ff0b48c1728522).
The model, prompt, citation protocol and search previews changed together.
This is a new baseline. The comparison cannot isolate the effect of any change.

Five answers passed acceptance and quote verification. All four scored answers
with expected sources cited every required source. Four of five scored
abstention decisions matched the annotations. One response included background
facts alongside a gap when full abstention was expected. Two input-budget
rejections and one mistyped read reference left three cases unscored for these
metrics. No schema or quote mismatch was observed. The 12 accepted claims
await independent human review.

The run recorded 25 request starts including two local rejections, zero
workflow deadlines, 5.817 s median and 8.190 s P95 wall time. At peak uncached
prices the reported token usage cost an estimated USD 0.0275934. Both saved
scores reproduced byte for byte with pinned Teto. See the
[aggregate report](knowledge-deepseek-2026-12-25.json) for slice denominators,
run pins and the USD 0.40 estimated ceiling. Private cases, journals and
individual responses remain local.
