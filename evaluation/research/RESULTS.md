# Keyword research release review

**Balanced passes the measured gates after a separate source review.** Balanced was selected before measurement
on application revision `46e89e9` (PR #36). No tuning or application changes were made.
The review covers the recorded run only. Strict and Broad have no live measurements.
The offline comparisons cannot establish which mode performs best.

## Results

The frozen [manifest](manifest.json) covers five synthetic PDFs, 24 indexed original pages
and the versioned annotations and rules. Each run used the same 50 case IDs with the specified scope.
Targets are direct recall 100%, semantic recall ≥95%, precision ≥90%, empty results 5/5,
zero out-of-scope citations, document and page accuracy 100% and independently reviewed
factual accuracy ≥95%. Counts below pool occurrences by query language.

| Provider / mode | Language | Direct | Semantic | Precision | Empty | Document | Page | Citation precision | Citation recall | Factual | Fact recall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Live / Balanced | All | 29/29 | 21/21 | 50/55 | 5/5 | 102/102 | 102/102 | 98/102 | 98/102 | 98/102 | 49/50 |
| Live / Balanced | en | 15/15 | 11/11 | 26/31 | 3/3 | 54/54 | 54/54 | 52/54 | 52/54 | 52/54 | 26/26 |
| Live / Balanced | es | 14/14 | 10/10 | 24/24 | 2/2 | 48/48 | 48/48 | 46/48 | 46/48 | 46/48 | 23/24 |
| Simulated / Balanced | All | 29/29 | 0/21 | 29/29 | 5/5 | 58/58 | 58/58 | 0/58 | 0/58 | 0/58 | 0/50 |
| Simulated / Balanced | en | 15/15 | 0/11 | 15/15 | 3/3 | 30/30 | 30/30 | 0/30 | 0/30 | 0/30 | 0/26 |
| Simulated / Balanced | es | 14/14 | 0/10 | 14/14 | 2/2 | 28/28 | 28/28 | 0/28 | 0/28 | 0/28 | 0/24 |
| Simulated / Broad | All | 29/29 | 0/21 | 29/29 | 5/5 | 58/58 | 58/58 | 0/58 | 0/58 | 0/58 | 0/50 |
| Simulated / Broad | en | 15/15 | 0/11 | 15/15 | 3/3 | 30/30 | 30/30 | 0/30 | 0/30 | 0/30 | 0/26 |
| Simulated / Broad | es | 14/14 | 0/10 | 14/14 | 2/2 | 28/28 | 28/28 | 0/28 | 0/28 | 0/28 | 0/24 |
| Simulated / Strict | All | 29/29 | 0/21 | 29/29 | 5/5 | 58/58 | 58/58 | 0/58 | 0/58 | 0/58 | 0/50 |
| Simulated / Strict | en | 15/15 | 0/11 | 15/15 | 3/3 | 30/30 | 30/30 | 0/30 | 0/30 | 0/30 | 0/26 |
| Simulated / Strict | es | 14/14 | 0/10 | 14/14 | 2/2 | 28/28 | 28/28 | 0/28 | 0/28 | 0/28 | 0/24 |

All four runs had zero retrieval and citation scope leaks, duplicate hits and failed jobs.
Live overall precision was 90.91%. Executive and finding sections each scored 49/51
for citation precision, citation recall and factual accuracy. Each section
had 51/51 correct documents and pages. R25 lost credit for f5.

## Source review after PR #37

A second pass compared all 50 stored raw responses against the five original PDFs
using a separate extraction path. The same assistant performed both passes.
Independence here means checking against primary evidence separately from generation,
ranking and the first scoring pipeline. There was no second human or external reviewer.

The review checked all 24 pages, all 55 hits, the five empty responses and all
102 claim occurrences, including 51 executive statements. The source text matched
70 statements verbatim. The other 32 were checked for meaning, amounts, deadlines,
negations, exceptions and scope. R21 matches the frozen lodging-limit fact f1.
R28 preserves the proof requirement. The exceptions in R41–R44 were retained.
The four notices in R41 contain no assertion. R25 was the only label change.

The reviewed factual result is **98/102 (96.08%)**, above the 95% threshold.
The original [provisional labels](https://github.com/ZhiouZhu2001/AIKnowledgeAssistant/blob/d9489d111f5c9ecd1a80961c83f08aa18a6ea973/evaluation/research/balanced-live.jsonl)
scored 100/102. The offline check binds this review to the frozen manifest and the
complete ordered observations using SHA-256. A changed snapshot requires fresh review.
The digest detects changes and does not judge claim meaning.

## Error review

- **R08 (English)** retrieved p10 alongside p8. The visitor badge statement is true
  but irrelevant to office access hours. Both occurrences (claims 2 and 4) and both
  citations lose credit under the frozen case rules despite correct source locations.
- **R25 (Spanish)** broadens rental cars in travel.pdf page 5 to vehicles in both
  sections. Manager approval is preserved, but the wider category exceeds f5.
  Both labels are null. The citations point to the correct page and lose support
  credit under the frozen rules. Retrieval still found p5.
- **R41 (English)** retrieved p3, p4, p5 and p11 alongside p21 and p1. The four extra
  passages had no verified claims. They reduce retrieval precision only. Both the
  standard hotel allowance and trade fair exception were reported.
- All other live cases had no scored errors.
- Each simulated mode missed R21–R40 and p3 in R45. Identity expansions and fixed
  vectors exercise literal retrieval without a useful semantic signal. R01–R20
  and R41–R45 use placeholder prose, so both sections score 0/29 on factual
  accuracy and citation precision and recall. These are regression fixtures.

Run `python -m evaluation.research.release` for every case, error position and raw denominator.
[Live observations](balanced-live.jsonl) include the actual claim text and reviewed labels.
[Simulated observations](simulated.jsonl) are regenerated in the database test and compared
with the saved rows. Raw reports stay local. The extractor matches quoted evidence to the
frozen document and page, then reads Markdown links and reference locations separately.
Review each claim against the original passage, including qualifiers, and resolve differences
before signing off. The scorer does no natural language judging.

## Reproduction and safeguards

Use the [README test setup](../../README.md#validate-keyword-research). To retain simulated
reports, set `RESEARCH_SIM_OUTPUT` to a new local scratch directory for the matrix test.
Run just one database suite at a time. Temporary tables and a rollback isolate each corpus.

One separately authorized Balanced run used OpenAI gpt-5.4-mini and text-embedding-3-small.
Reported token usage priced at USD 0.75/4.50 per million chat input/output tokens and
USD 0.02 per million embedding tokens yielded an estimated USD 0.109344 including ingestion,
before cache discounts and with per-call rounding. The guarded amount was USD 0.164088
against USD 2. This is not an invoice.

Every new paid run requires fresh approval of provider, inputs, scope and budget.
Recheck rates and limits first. Only for a newly authorized identical run, use
`uv run --locked --env-file .env python -m evaluation.research.live --approved-usd 2 --output .scratch/new-run`
with tracing disabled and the isolated test database ready. The runner reserves costs
before requests and retains unknown charges. Preserve partial output if stopped.
Never retry automatically or use annotations as model inputs. Apply `observations`
to raw reports, review and label atomic claims according to [rules](rules.md), then
pass the labelled rows to `assess`. Never overwrite previous evidence.

## Regression evidence

- The isolated PostgreSQL suite covers scope after rewrites, OCR changes, page gaps,
  hostile text, queue interruption, the 100/101 approval boundary, usage, partial retries,
  historical sources, Markdown generation and exact download bytes.
- Chromium tests cover permission denial, cancellation, write failure, collisions and
  recovery from stored Markdown without another research request.
- [PR #36](https://github.com/ZhiouZhu2001/AIKnowledgeAssistant/pull/36) recorded native Chrome
  folder authorization at localhost (127.0.0.1 port 8080), a byte-identical
  `Local-test_20260103_110000.md` and remembered destination after reload with simulated data.
  This review reuses that evidence on unchanged application code. Edge was tested separately.
- Microsoft Edge 159.0.4402.55 on Windows used the production frontend at
  `http://127.0.0.1:18737` with a local fixture serving the stored R01 Markdown.
  The native folder picker and edit permission prompt authorized an empty test directory.
  Reload retained the destination. After confirmation Edge displayed Saved and wrote
  `EdgeCheck_20260103_110000.md`. The only file matched the original 1,831 UTF-8 bytes
  exactly (SHA-256 `0bb6105872e2c4d5855eaa8b1eb5a99e724e4d0159ad10701ffcf25bc9e2bd5f`).
  The picker and file system were real. The API was simulated and no provider was called.
