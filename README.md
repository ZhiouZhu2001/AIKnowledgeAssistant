# AI Knowledge Assistant

Ask questions about local PDF collections from a React web app. Upload one or more PDFs, then ask a question in the same workspace. Answers show the source filenames and original page numbers. The app can also report that the library is empty or that the available evidence is insufficient.

The app runs locally with Docker Compose. FastAPI serves the API, LangChain handles text splitting and OpenAI model calls, LangGraph routes questions, and PostgreSQL 17 with pgvector stores and searches the index. Indexing and question answering require an OpenAI API key. OCR runs locally when enabled.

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

    foreach ($migration in '.\sql\001_init.sql', '.\sql\002_ocr_index.sql', '.\sql\003_page_coverage.sql') {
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

## Repository references

- [API source](src/ai_knowledge_assistant/main.py) and [answer workflow](src/ai_knowledge_assistant/answer_graph.py)
- [SQL migrations](sql/001_init.sql) and [OCR index migration](sql/002_ocr_index.sql)
- [Evaluation runner](evaluation/run.py), [development questions](evaluation/dev.jsonl), and [acceptance questions](evaluation/acceptance.jsonl)
