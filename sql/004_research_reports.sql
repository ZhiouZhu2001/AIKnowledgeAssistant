CREATE TABLE IF NOT EXISTS research_reports (
    id uuid PRIMARY KEY,
    request_id text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    keyword text NOT NULL,
    scope jsonb NOT NULL,
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'completed', 'no_matches', 'failed')),
    markdown text,
    diagnostic text
);

CREATE INDEX IF NOT EXISTS research_queue
    ON research_reports (created_at, id) WHERE status = 'queued';
