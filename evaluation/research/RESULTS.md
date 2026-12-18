# Keyword research release review

**Hold release for independent factual review.** Balanced was selected before measurement
on application revision `46e89e9` (PR #36). No tuning or application changes were made.
All measured numeric thresholds pass provisionally. Strict and Broad have no live measurements.
The offline comparisons cannot establish which mode performs best.

## Results

The frozen [manifest](manifest.json) covers five synthetic PDFs, 24 indexed original pages
and the versioned annotations and rules. Each run used the same 50 case IDs with the specified scope.
Targets are direct recall 100%, semantic recall ≥95%, precision ≥90%, empty results 5/5,
zero out-of-scope citations, document and page accuracy 100% and independently reviewed
factual accuracy ≥95%. Counts below pool occurrences by query language.

| Provider / mode | Language | Direct | Semantic | Precision | Empty | Document | Page | Citation precision | Citation recall | Factual | Fact recall |
|---|---|---|---|---|---|---|---|---|---|---|---|
| Live / Balanced | All | 29/29 | 21/21 | 50/55 | 5/5 | 102/102 | 102/102 | 100/102 | 100/102 | 100/102 | 50/50 |
| Live / Balanced | en | 15/15 | 11/11 | 26/31 | 3/3 | 54/54 | 54/54 | 52/54 | 52/54 | 52/54 | 26/26 |
| Live / Balanced | es | 14/14 | 10/10 | 24/24 | 2/2 | 48/48 | 48/48 | 48/48 | 48/48 | 48/48 | 24/24 |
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
Live overall precision was 90.91%. Executive and finding sections each scored 50/51
for citation precision, citation recall and provisional factual accuracy. Each section
had 51/51 correct documents and pages. No expected fact was missing.

## Error review

- **R08 (English)** retrieved p10 alongside p8. The visitor badge statement is true
  but irrelevant to office access hours. Both occurrences (claims 2 and 4) and both
  citations lose credit under the frozen case rules despite correct source locations.
- **R41 (English)** retrieved p3, p4, p5 and p11 alongside p21 and p1. The four extra
  passages had no verified claims. They reduce retrieval precision only. Both the
  standard hotel allowance and trade fair exception were reported.
- All other live cases, including all Spanish queries, had no scored errors.
- Each simulated mode missed R21–R40 and p3 in R45. Identity expansions and fixed
  vectors exercise literal retrieval without a useful semantic signal. R01–R20
  and R41–R45 use placeholder prose, so both sections score 0/29 on factual
  accuracy and citation precision and recall. These are regression fixtures.

Run `python -m evaluation.research.release` for every case, error position and raw denominator.
[Live observations](balanced-live.jsonl) include the actual claim text and provisional labels.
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
  This review reuses that evidence on unchanged application code. Edge controls were checked,
  but a native Edge write remains unverified.
