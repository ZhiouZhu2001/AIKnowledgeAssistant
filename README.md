# AI Knowledge Assistant

Ask a question about your PDFs or research a topic across the collection. Both workflows use the same Library and cite the original files and pages.

| What you need | Where to start | What you get |
| --- | --- | --- |
| A specific answer | **Ask your documents** | An answer with sources, or a message explaining that evidence is insufficient. |
| A review of related passages | **Keyword research** below the question box | A background search across English and Spanish text, a cited executive summary and findings grouped by keyword. |
| A previous result | **Research reports** | Searchable history, a read-only preview, recorded usage, recovery actions and Markdown exports. |

[Start the app](#start-the-application) · [Try a report](#generate-a-research-report) · [Check job status](#follow-a-research-job) · [Save a copy](#save-markdown-to-a-local-folder) · [Review acceptance results](#acceptance-results)

The app runs locally with Docker Compose. FastAPI serves the API, LangChain handles text splitting and OpenAI model calls, LangGraph routes questions and coordinates background reports, and PostgreSQL 17 with pgvector stores and searches the index. Indexing, question answering and keyword research require an OpenAI API key. OCR runs locally when enabled.

## Start the application

Use PowerShell from the project directory. Install Docker Desktop with Docker Compose and have it running. Install `uv` if you plan to run tests or evaluations from the host.

Add these values to the local `.env` file:

~~~dotenv
KNOWLEDGE_DB_PASSWORD=<local database password>
OPENAI_API_KEY=<your OpenAI API key>
~~~

Add `KNOWLEDGE_TEST_DB_PASSWORD` and `KNOWLEDGE_EVAL_DB_PASSWORD` for the isolated test and evaluation databases. Use the existing database password when reusing an initialized Docker volume. Keep `.env` local.

Define this database initialization helper once per PowerShell session. It applies the migrations in order and stops if any migration fails.

~~~powershell
function Initialize-KnowledgeDb {
    param(
        [Parameter(Mandatory)] [string] $Service,
        [Parameter(Mandatory)] [string] $DbUser,
        [Parameter(Mandatory)] [string] $Database,
        [string[]] $ComposeOptions = @()
    )

    foreach ($migration in '.\sql\001_init.sql', '.\sql\002_ocr_index.sql', '.\sql\003_page_coverage.sql', '.\sql\004_research_reports.sql', '.\sql\005_chunk_positions.sql', '.\sql\006_report_queue.sql', '.\sql\007_report_approval.sql', '.\sql\008_report_relevance.sql', '.\sql\009_cited_reports.sql', '.\sql\010_report_recovery.sql', '.\sql\011_report_versions.sql', '.\sql\012_report_deletions.sql') {
        Get-Content -Raw -LiteralPath $migration |
            docker compose @ComposeOptions exec -T $Service psql -X -U $DbUser -d $Database -v ON_ERROR_STOP=1 --single-transaction -f -
        if ($LASTEXITCODE -ne 0) {
            throw "Migration failed: $migration"
        }
    }
}
~~~

Start PostgreSQL and repeat the readiness check until it prints `accepting connections`.

~~~powershell
docker compose up -d db
docker compose exec -T db pg_isready -h 127.0.0.1 -U postgres -d ai_knowledge_assistant
~~~

Apply the migrations, start the web app, and check the API through the web proxy.

~~~powershell
Initialize-KnowledgeDb -Service db -DbUser postgres -Database ai_knowledge_assistant
docker compose up -d --build web
Invoke-RestMethod 'http://127.0.0.1:8080/api/health'
~~~

If the health check runs before startup completes, retry it. Open the [web app](http://127.0.0.1:8080) or the [FastAPI OpenAPI UI](http://127.0.0.1:8000/docs).

### Upgrade an existing installation

Let active jobs finish, then stop the old worker with `docker compose stop worker`. Run the initialization helper above against the existing database to apply [all migrations](sql), including page coverage, passage positions, report history, approvals, recovery and versioning. Rebuild the API, worker and web app together using `docker compose up -d --build web`. Use the same Compose files throughout if [OCR is enabled](#enable-optional-ocr). Verify that `docker compose ps` lists `db`, `api`, `worker` and `web`. The API and worker share the configured OpenAI key.

## Use the Reading room

- Open **Add a PDF** in the **Library**, choose a PDF, and select **Upload**. The Library refreshes after indexing.
- Check PDFs in **Library** to limit the search. **Select all** adds every match across all pages of the current filter. **Clear selection** also clears hidden files. Your browser remembers the selected IDs, filenames and revisions locally.
- Enter a question in **Ask your documents**. Confirm the selected names and IDs, or cancel to revise them. With no selection, questions search the entire indexed Library immediately. If a selected PDF is missing or its index changed, review it and submit again. Open **Sources** beneath an answer to see the cited filenames and original PDF page numbers.
- When the Library or Sources list has more than five files, use its search box to filter by filename or use the page controls to browse.
- Use **Check connection** to verify that the web app can reach the API. If a failed request shows a Request ID, use it to find the matching API log.

### Check index coverage

The Library counts each indexed page once, even when it contains multiple chunks. Open **Page details** for original page numbers grouped by extracted text, OCR, no searchable text, disabled OCR and extraction failures. Index coverage measures how many original pages are searchable. It cannot tell you whether a question retrieved every relevant passage.

Apply the [coverage migration](sql/003_page_coverage.sql) to existing databases before updating the API. Older indexes stay searchable with unknown totals. Re-upload the original PDF to rebuild its index, enabling OCR again for previously recognized scans. Rebuilding can incur embedding costs and requires renewed confirmation for previously selected documents.

To test with [the mixed PDF](tests/fixtures/mixed-sample.pdf), upload it without OCR first. Pages 1 and 3 are searchable. Page 2 has no text and page 4 needs OCR. Re-upload with OCR enabled to index page 4 and increase coverage from 50% to 75%.

### Generate a research report

Try this walkthrough with the [travel allowance PDF](tests/fixtures/test-sample.pdf) and [receipts PDF](tests/fixtures/receipts-sample.pdf).

1. Upload both PDFs and check their names in the Library. Leave the question box empty. The keyword form works independently.
2. Enter `hotel allowance, price, receipts` in **Keyword research**. Separate phrases with commas or new lines. The field accepts up to 200 characters. A passage can match any term. Repeated terms keep the first spelling after case and whitespace normalization.
3. Choose **Balanced** and **English** for this example. Try **Spanish** for a Spanish summary of the same English evidence, or **Auto Detect** to let the app choose. Quotations stay in the source language.
4. Optionally select **Choose folder** in desktop Chrome or Edge before submitting. Approve a directory and keep the tab open for automatic saving. You can also download the result later.
5. Select **Generate report**. Check the filenames, IDs, mode and language, then choose **Confirm**. With no PDFs checked, review the entire indexed Library. New uploads stay outside this run. If a matching report exists, open it for free or explicitly request a new version.
6. Follow the job in **Research reports**. You can switch back to ask questions while the worker runs. If the job pauses for approval, review [the projected work](#approve-a-large-report).
7. In the preview, follow the hotel allowance reference to page 1 of `test-sample.pdf`. Look for the €500 nightly allowance and check the receipt deadline on page 2 of `receipts-sample.pdf`. The amount is a reimbursement limit. A search for `price` can surface it even when the passage never uses that word.

**Data and charges.** The worker sends keywords to OpenAI for bilingual expansion and embeds the distinct phrases. It sends relevant PDF or OCR passages for semantic review, drafting and citation checks. Confirm only if you may share that content. Expansion and embedding can incur charges before the large-report approval step. A stale selection stops the worker before expansion.

### Choose a search mode

**Search phrases** maps each original keyword to its variants. The worker checks the returned terms and rejects a variant below 0.20 cosine similarity to its original term. PostgreSQL searches phrases with English and Spanish stemming and pgvector compares each scoped chunk against the query vectors. Choose **Search mode** before confirming. The API accepts a lowercase mode in POST /reports. Omission selects balanced. Changing modes requires a new submission key.

| Mode | Minimum cosine similarity | Minimum relevance score | Intended use |
| --- | ---: | ---: | --- |
| Strict | 0.45 | 0.85 | Prioritize precision |
| Balanced (default) | 0.35 | 0.65 | Balance coverage and precision |
| Broad | 0.25 | 0.45 | Include weaker connections |

Each new run stores its settings. The first cutoff controls vector retrieval. The second applies to the model's assessment of each original term and passage. The worker considers supporting evidence, exceptions and contradictions. It rejects unrelated semantic matches regardless of score. Independent literal, translated and pricing matches survive a rejected semantic judgment. Older queued or paused reports retain their original behavior without extra model calls.

Open **Relevance decisions** in the preview to inspect the term, PDF, pages, OCR source, original match types, category, score, outcome and explanation. Check the original passage before relying on a judgment. A model score is not a calibrated probability. Missing, duplicate or unrecognized references fail the run. Previously validated batches remain available.

The development tests use simulated responses and a separate studio access policy. Run the database suite with `-k relevance` to exercise these examples. The frozen benchmark was excluded from threshold selection. [Live results](#acceptance-results) cover Balanced only.

The search covers all confirmed indexed PDFs including OCR, with no top-k cutoff. Direct matches come first and survive low similarity scores. A finding can carry several match reasons. Price searches such as *price*, *cost*, *precio* and *tarifa* also look for related pricing terms and explicit currency amounts. The amount rule for *hotel price* or *precio del hotel* requires the subject in the same chunk. Check the original wording before interpreting a reimbursement limit as a selling price.

Use the **Keyword index** to jump to a numbered finding and see why it matched. Multiple terms can point to the same excerpt. Counts refer to distinct findings. A phrase that spans two consecutive pages cites both, with OCR pages identified. Different PDFs retain their own findings, even when filenames or text coincide.

New indexes record character offsets within each page. The worker merges overlapping matches before counting them. Older indexes stay searchable without re-embedding. For those indexes, the worker checks adjacent chunks on the same page for a shared suffix and prefix of at least two words, up to 100 characters. Ambiguous repeats may remain separate. Existing reports are unchanged. The worker does not write files to your computer.

### Interpret coverage and empty results

**Retrieval coverage** shows page counts for each confirmed PDF and the full search. Index coverage divides indexed pages by original pages. Search coverage divides pages actually searched by indexed pages. For example, searching all 80 indexed pages of a 100-page PDF gives 80% index coverage, 100% search coverage and 20 unindexed pages. Neither percentage measures how many relevant passages were found. If any original page count is unknown, the combined original and unindexed totals and index coverage stay unknown. Reindexing does not change saved results.

**No matches** saves a dated history entry with coverage and known gaps without creating an empty Markdown file. A search with no usable text fails. If the confirmed index changes or becomes unavailable, review the Library and start a fresh run. For processing failures, find the request ID in `docker compose logs worker`. For persistent queued jobs, check `docker compose ps worker`.

### Follow a research job

The PostgreSQL queue keeps the original submission time. One worker at a time processes eligible jobs in order. A session advisory lock covers the entire job, including commits between stages. Use a dedicated database session for the worker. Jobs awaiting approval retain their place while later eligible jobs run.

**Research reports** shows the stage, completed stage count and original request ID. The three stages expand and embed keywords, search PDFs, then review semantic candidates and prepare the report. You can ask questions or submit more reports while work runs. If a worker disconnects, the next worker marks the interrupted job failed and preserves its last stage and diagnostic. The worker never resumes interrupted spending automatically.

### Approve a large report

The worker counts distinct passages after merging overlapping chunks. Up to 100 passages proceed automatically. At 101 or more, open **Research reports** and choose **Approve** or **Cancel report**. While waiting, the worker can take another job. Approval resumes from the saved evidence, even after a restart. Cancelling leaves the recorded usage in history and discards the pending evidence. Neither action repeats keyword expansion or embedding.

**Projected additional work** estimates the size of the saved text at one token per four characters, rounded up per passage. The review estimate counts each semantic term and passage pair and allows up to eight pairs per request. New jobs also budget two requests per batch of up to eight passages for drafting and citation checks. The text estimate excludes repeated inputs, prompts, outputs and retries. Review, drafting and citation checks wait for required approval. Expansion and embedding may already have incurred charges before the pause.

**Recorded usage** shows provider token counts, request attempts, retries and active processing time. Expand **Usage by stage** for details. Queue and approval wait times are excluded. The worker retries a transient connection error, timeout, temporary rate limit or supported server error once per request during an active run. Permanent errors and invalid responses require manual intervention. If an attempt lacks usage data, the affected total and cost remain unavailable.

To estimate costs, optionally set RESEARCH_PRICING in the worker environment to a JSON object with currency and rates per million tokens for the configured models. The following example uses fictional rates for testing.

~~~dotenv
RESEARCH_PRICING='{"currency":"EUR","input_tokens":2,"output_tokens":10,"embedding_tokens":1}'
~~~

Each run retains its own rates. Missing or invalid pricing leaves the estimate unavailable. Estimates use the supplied rates and may differ from the provider invoice.

API clients can send POST /reports/{id}/approve or POST /reports/{id}/cancel. Only reports awaiting approval accept an approval decision. Repeating the same decision returns the existing outcome. A conflicting decision returns HTTP 409.

### Stop or resume a report

In **Research reports**, choose **Cancel report** while queued or running. A model request already in flight can finish and incur charges. The worker stops scheduling further requests. If a batch has finished citation checks, you can still read its findings in a clearly marked partial report.

- **Partial** means a later step failed after usable findings were saved. Check the stage, request ID and affected PDF pages.
- **Failed** means processing failed before usable results or the worker was interrupted. Interruptions retain any saved partial preview.
- **Cancelled** records a reader's stop request. Cancelling at the approval gate discards pending evidence as before.
- **No matches** means the search completed without matches. No empty report file is created for any outcome.

Choose **Retry unfinished work** after checking the cause. The same report keeps its confirmed scope, prior approval, saved batches and usage. A request interrupted before its response was saved may be sent again. If the confirmed sources changed before retrieval, review the Library and submit a fresh search.

API clients read the current attempt from GET /reports/{id}. Send POST /reports/{id}/cancel?attempt=N for active jobs or POST /reports/{id}/retry?attempt=N for recoverable jobs. Replaying a retry for an older attempt never schedules another job. Recovery data can include source passages and drafts in PostgreSQL until completion. The API does not expose the recovery state.

If a submission times out, repeat the same search with the same PDF versions in the same tab, even after reloading. The browser keeps a UUID keyed by a digest of the request in session storage until it receives the job ID. A new confirmation after success starts a separate job. Check history first if the tab was closed.

API clients can supply a UUID in the HTTP header *Idempotency-Key* to recover the same job after a lost response. Reusing the key with a different normalized keyword or PDF revision map returns HTTP 409. A new key or an omitted header starts a new submission.

The browser submits `keyword` and a nonempty `document_revisions` map from `GET /documents` to `POST /reports`. HTTP 202 includes the report ID and request ID. Use `GET /reports` for history and `GET /reports/{id}` for the frozen scope, outcome and Markdown. HTTP 409 requires scope review.

### Read a cited report

Choose **Auto Detect**, **English** or **Spanish** before confirming a search. Auto Detect uses the query language when clear, then the predominant language among matched passages. Ties and unknowns default to English. The API stores the requested choice in `language` (`auto`, `en`, `es`) and the resolved language in `report_language`. Jobs submitted before the upgrade skip the new model calls.

PDF text and OCR output are treated as untrusted evidence. Instructions inside a document cannot authorize spending, change the confirmed scope or select a local folder.

Follow a reference from the executive summary to its finding to check the PDF name, one-based page number and original excerpt (up to 300 characters). Shared passages appear once. Conflicting sources keep separate findings. The worker checks quotes against stored text and asks the model in a separate call whether each quote supports its claim in context. Unsupported claims are omitted and gaps are counted. These checks can miss mistakes. Review the cited passages before relying on a conclusion.

### Save Markdown to a local folder

In desktop Chrome or Edge, use **Choose folder** below the keyword input. Choose a directory you trust and approve the browser prompt. **Change folder** selects another destination and **Clear folder** forgets the selection. The browser keeps the directory handle and save receipts in IndexedDB for this site and browser profile. The API never receives a folder path or a handle.

Keep the tab open while a new report runs. You can switch back to the question workspace. A completed report, or a partial or cancelled report with usable findings, is saved once per attempt. Filenames use sanitized keywords and the creation time in UTC, for example `hotel_20260103_110000.md`. Incomplete copies include `_partial`. Existing names are skipped using `_2`, `_3` and so on. No findings means no file.

**Local copy** is separate from the research status. If the tab closed before saving, the folder changed, or permission expired, open the report and choose **Save again** after checking the current destination. Only a reader action can request renewed access. Saving a historical report uses its stored Markdown without another model call. **Download Markdown** remains available without folder access. Removing a history entry or clearing the selection leaves existing copies untouched.

Browser tests exercise real file handles in browser storage with a controlled picker. For a native check, choose an empty test directory in desktop Chrome or Edge, generate a report with a simulated provider, compare the file with the stored Markdown, reload and verify that no additional copy appears.

### Search, download and delete reports

On desktop, **Research reports** places the list beside the read-only preview. Search keywords and combine a report status with inclusive UTC dates. Timestamps in the list use your local time. Each page shows up to ten results, newest first. On mobile, select a report and use **Back to reports** to restore the previous filters, page and reading position.

**Download Markdown** saves the stored UTF-8 report through the browser without folder permissions or model calls. Incomplete downloads have a `-partial` suffix. Entries without content have no download. The read-only preview blocks raw HTML, embedded images and links outside the report. Treat downloaded document content as untrusted in other applications.

Reports remain in history until explicitly deleted. Cancel active work first. Confirm **Delete from history** to permanently remove one report, its saved evidence and recovery data. Library PDFs and downloaded files are unaffected. Only the submission key, fingerprint and version number are retained to prevent duplicate work and version reuse.

GET /reports accepts q, date_from, date_to, status, page and page_size (1–100, default 10). The response is a list with the filtered total in X-Total-Count. GET /reports/{id}/download returns the stored Markdown attachment. DELETE /reports/{id} returns HTTP 204 on success or HTTP 409 for active work. A replay of a deleted submission key returns HTTP 410.

### Reopen or regenerate a report

After confirmation, the Reading room checks for the latest completed report with equivalent inputs. Choose **View existing report** to read it without new model calls, **Cancel** to return to the search, or **Generate new version** to run again and keep both results. Each submission in a group gets a version number, including unfinished attempts. A retry stays on the same version.

The comparison ignores keyword order, case, repeated terms and extra spaces. It includes the confirmed PDF identities, content hashes, index revisions, language setting, mode, thresholds, configured model names and versioned prompts and processing rules. OCR upgrades or changed settings start a different group. Reports saved before migration 011 stay readable but lack the provenance needed for a reuse offer.

Expand **Run manifest** to inspect terms, search phrases, language, models, rules and original evidence. Source spans identify the contributing chunks with one-based PDF pages and zero-based, end-exclusive character offsets within each page. Legacy offsets may be unavailable. Excerpts and citations stay attached to the saved report after the Library changes. Provider revisions are recorded when reported as a version of the configured model. An alias alone cannot reveal an unannounced provider update.

API clients can POST the search body to /reports/lookup without queuing work. For a combined lookup and submission, send Report-Policy: offer with POST /reports. A match returns HTTP 200 with an existing report summary. Otherwise the server queues a run and returns HTTP 202. Report-Policy: fresh is the default for direct submissions. Reuse an Idempotency-Key only when retrying the same submission. Use a new key for deliberate regeneration.

When changing prompts or processing rules, bump the corresponding version in src/ai_knowledge_assistant/manifest.py. A worker with incompatible settings stops before making model requests.

## Try a cross-document question

1. From **Add a PDF**, upload [the travel allowance PDF](tests/fixtures/test-sample.pdf) and [the receipts PDF](tests/fixtures/receipts-sample.pdf).
2. Ask “What is the nightly hotel allowance, and when are itemized hotel receipts due after checkout?” Expect €500 per night from `test-sample.pdf` page 1 and a 14-day deadline from `receipts-sample.pdf` page 2.
3. Ask “What time does hotel breakfast start?” With only these two PDFs indexed, the app should report insufficient evidence and return no citations.

## Enable optional OCR

The upload checkbox is off by default. To try it, build the API image with OCRmyPDF and English Tesseract support, then restart the web proxy so it resolves the rebuilt API container.

~~~powershell
docker compose -f compose.yaml -f compose.ocr.yaml up -d --build web
docker compose -f compose.yaml -f compose.ocr.yaml restart web
Invoke-RestMethod 'http://127.0.0.1:8080/api/health'
~~~

Select the OCR checkbox when uploading an image-based PDF. The application adds recognized text only for selected image-bearing pages without extractable text. Citations keep the page numbers from the original PDF. Try uploading the [sample scan](tests/fixtures/scanned-sample.pdf) with **Use OCR for scanned pages** selected.

## Develop the frontend

Keep the API running at `http://127.0.0.1:8000`. From the project directory, use Node.js 24 and run:

~~~powershell
Set-Location .\frontend
npm ci
npm run dev -- --host 127.0.0.1
~~~

Open the URL Vite prints. The dev server forwards `/api` requests to the local FastAPI service. From `frontend`, run `npm run lint` and `npm run build` to check the frontend before review.

### Question scope

`GET /documents` returns each indexed PDF's `document_id`, `filename` and opaque `revision`. Send a nonempty `document_ids` array with the question to `POST /ask` to limit both retrieval attempts. Omit the array to search the whole Library. To detect changes such as an OCR upgrade, include `document_revisions` keyed by those same IDs, using the revisions returned by the Library. The Reading room sends both fields for selected PDFs.

A missing or changed document returns HTTP 409 with `detail.stale_document_ids`. Refresh the Library and review the selection before retrying. An empty ID array or mismatched revision keys return HTTP 422.

## Run tests

The default suite uses local fixtures and test doubles for external providers.

Run the Reading room browser tests from `frontend` after `npm ci`. Playwright starts its own local server and simulates the API.

~~~powershell
npx playwright install chromium --only-shell
npm run test:browser
~~~

Run the backend tests from the project root.

~~~powershell
uv sync --locked
uv run --locked pytest -q
~~~

For PostgreSQL integration tests, set `KNOWLEDGE_TEST_DB_PASSWORD`, start `db_test`, then wait for the readiness check to report `accepting connections`.

~~~powershell
docker compose --profile test up -d db_test
docker compose --profile test exec -T db_test pg_isready -h 127.0.0.1 -U test_user -d ai_knowledge_assistant_test
~~~

~~~powershell
Initialize-KnowledgeDb -Service db_test -DbUser test_user -Database ai_knowledge_assistant_test -ComposeOptions @('--profile', 'test')
uv run --locked --env-file .env pytest -q --db-integration tests/test_database.py
~~~

The application, integration tests, and evaluation use separate databases and volumes. The regular stack exposes PostgreSQL on host port 5433, the test database on 5434, and the evaluation database on 5435.

### GitHub Actions

The **Offline tests** workflow runs the Python 3.11 suite against an isolated pgvector service on pushes and pull requests. A separate job runs frontend lint, the production build and Chromium tests. Neither job needs a model API key. [GitHub Actions workflow](https://github.com/ZhiouZhu2001/AIKnowledgeAssistant/actions/workflows/offline-tests.yml)

## Troubleshoot a request

Start with `docker compose ps` and the page's **Check connection** button. If a failed request shows a Request ID, copy it and look up the matching API log.

~~~powershell
$requestId = '<request ID from the page>'
docker compose logs --tail 100 api | Select-String -SimpleMatch $requestId
~~~

If you started the stack with the OCR overlay, pass `-f compose.yaml -f compose.ocr.yaml` to the log command as well. A scan-only PDF uploaded with OCR off should return HTTP 422 with a message that the PDF has no extractable text.

## Acceptance results

[Issue #5](https://github.com/ZhiouZhu2001/AIKnowledgeAssistant/issues/5) and its 16 child issues are complete. The [release review](evaluation/research/RESULTS.md) records the source checks and browser evidence. The following results apply to the **Balanced** operating point on five synthetic PDFs with 24 indexed pages.

The 50 cases include 10 English direct searches, 10 Spanish direct searches, 10 cross-language queries, 10 semantic queries, five multi-keyword cases and five searches with no relevant evidence. A query can require multiple passages.

| Measure | Recorded live result | Acceptance target |
| --- | ---: | ---: |
| Direct-match recall | 29/29 (100%) | 100% |
| Semantic recall | 21/21 (100%) | ≥95% |
| Retrieval precision | 50/55 (90.91%) | ≥90% |
| Correct no-match outcomes | 5/5 | 5/5 |
| Out-of-scope citations | 0 | 0 |
| Correct document identities | 102/102 (100%) | 100% |
| Correct original page numbers | 102/102 (100%) | 100% |
| Factual accuracy | 98/102 (96.08%) | ≥95% |
| Citation precision | 98/102 (96.08%) | Report separately |
| Citation recall | 98/102 (96.08%) | Report separately |
| Expected facts stated correctly | 49/50 (98%) | Report separately |

**What the errors mean.** R08 returned an unrelated visitor badge rule alongside office hours. R41 added four irrelevant passages without verified claims. R25 broadened rental cars to vehicles in Spanish. R08 and R25 each lost credit once in the executive summary and once in the findings. Both sections scored 49/51 for factual accuracy. Correct page numbers alone do not establish support.

The same assistant performed a separate source review against the original PDFs using a second extraction method. No external reviewer participated. The review applies only to the recorded inputs and labels. Changing either requires a fresh review.

**Test evidence**

- The [merged CI run](https://github.com/ZhiouZhu2001/AIKnowledgeAssistant/actions/runs/50372396809) passed both jobs. The local acceptance run passed 154 backend tests including local changes, 34 Chromium tests, frontend lint and the production build.
- Regression checks covered OCR updates, selection after question rewrites, hostile text, overlapping passages, the 100/101 approval boundary, usage tracking, worker interruption, targeted retries and historical evidence after reindexing.
- Native Chrome and Edge checks used real folder permissions and compared saved Markdown byte for byte with stored reports. Automated tests also covered collisions, lost permissions, closed tabs, write failures and download recovery without new model calls.
- Simulated providers exercised all 50 cases in each of Strict, Balanced and Broad. Only Balanced ran against live models. The estimated cost for that run including ingestion was USD 0.109344 against a USD 2 limit. Each additional live evaluation requires separate approval for its inputs, scope and budget.

## Validate keyword research

Read the [release review](evaluation/research/RESULTS.md) and [frozen scoring rules](evaluation/research/rules.md).
After initializing the isolated database above, run these commands from the repository root.
Stop other tests against the same database first. Workers share a queue lock.

~~~powershell
uv run --locked --env-file .env python -m pytest -q --db-integration
uv run --locked python -m evaluation.research.release
~~~

The first command exercises uploads, API submission, worker processing and stored reports with simulated providers.
The second recomputes counts from recorded observations without network calls. Inspect each mode's
`languages`, `sections` and `cases` for denominators, missed passages, extra hits and claim errors.
Run the frontend checks above separately. Never tune on these cases.

### Diagnose a report

| Symptom | What to check |
| --- | --- |
| Missing pages | Compare original, indexed and searched page counts. Inspect extraction gaps. Re-upload image pages with OCR enabled and confirm the new revision. Unknown totals on older PDFs require reindexing. |
| Missing or unexpected match | Verify confirmed filenames and revisions, search phrases, mode and the original passage. Compare literal and semantic matches separately. A fully indexed PDF can still have missed matches. |
| Incorrect citation | Follow the reference from both the summary and finding. Check the saved excerpt, document identity and one-based page in the original revision. Keep the report ID and any scope leak for investigation. |
| Stalled or incomplete job | Check the status, last stage and usage. Inspect `docker compose logs --tail 100 worker` with the same compose files used at startup. Review any approval request above 100 passages. Restart a stopped worker and review remaining work before retrying a partial report. |
| Folder save failed | Keep the finished report. Reauthorize a writable folder and retry saving or download Markdown from the archive. Check for an existing file or local edits before saving again. Neither recovery path requires regenerating the report. |

## Repository references

- [API source](src/ai_knowledge_assistant/main.py) and [answer workflow](src/ai_knowledge_assistant/answer_graph.py)
- [SQL migrations](sql/001_init.sql) and [OCR index migration](sql/002_ocr_index.sql)
- [Evaluation runner](evaluation/run.py), [development questions](evaluation/dev.jsonl), and [acceptance questions](evaluation/acceptance.jsonl)
