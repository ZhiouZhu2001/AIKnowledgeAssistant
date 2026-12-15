# Research acceptance rules v1

This synthetic holdout contains 50 queries and 24 original passages across five PDFs. It is separate from the question benchmark and all development examples. Never tune prompts, thresholds or ranking on these PDFs, annotations or simulated scores. Use independent development documents. Freeze each candidate system before scoring. A change to this holdout or these rules requires a new reviewed benchmark version and manifest.

## Independent review

Give the system only the scoped PDFs, terms and search mode. Preserve the raw response. A reviewer maps each returned span to its canonical passage ID by exact document identity, one-based original page and quoted evidence. Each PDF page contains one passage. Map overlapping chunks to the same ID. Include irrelevant hits and scope leaks. Unknown retrieval IDs invalidate the run. Review original citations independently of the model's proposed location. Use a nonexistent passage ID for a fabricated citation.

Split findings and executive summaries into atomic claims. Record every occurrence, even if uncited. Independently map each accurate claim to the equivalent expected fact ID for this case, checking qualifiers and contradictions against the original text. Use null for an inaccurate, fabricated or unsupported-by-corpus assertion. A correct claim with missing citations still receives its fact ID. Resolve disagreements before entering judgments. The scorer consumes reviewer labels and cannot judge prose on its own.

## Counting

Cases combine terms with OR. Literal matches are contiguous case-insensitive phrases in the original passage, within scope. Relevance comes from the union of the evidence IDs for expected facts. Direct recall counts recovered literal IDs over literal IDs. Semantic recall counts recovered relevant nonliteral IDs over relevant nonliteral IDs, including translations. Retrieval precision counts relevant hits over all distinct hits, including out-of-scope hits. Duplicates are listed separately. Page indexing coverage never enters these scores.

Document and page accuracy separately compare each cited field to the canonical passage, over all citations. Citation precision counts contributing citations over all citations. A citation contributes once per claim if its location is correct and it identifies a retrieved passage required by that claim. Extra, duplicate or wrong citations reduce precision. Citation recall counts fully supported claims over all claims, including executive claims. Every required passage must contribute. Extra references do not erase otherwise complete support.

Factual accuracy counts correct claim occurrences over all claim occurrences. Fact recall counts distinct expected facts stated over all expected facts. No-match accuracy counts explicit no_matches results with no claims or hits over the five empty cases. Failures never count as successful empty results. Keep failures and missed facts visible even if a denominator is zero. Any scope leak requires investigation regardless of the aggregate score.

Case metrics contain [numerator, denominator]. Mode and query-language metrics sum counts before division and report [numerator, denominator, ratio]. Round to six decimal places and use null when the denominator is zero. Unsupported and inaccurate claim positions are one-based in input order. Compare modes on identical complete sets only.
