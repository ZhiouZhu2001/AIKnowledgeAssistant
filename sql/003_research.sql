CREATE TABLE IF NOT EXISTS research_reports (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    queued_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    request_id text NOT NULL,
    fingerprint text NOT NULL,
    keywords jsonb NOT NULL,
    documents jsonb NOT NULL,
    language text NOT NULL CHECK (language IN ('auto', 'en', 'es')),
    precision_mode text NOT NULL CHECK (precision_mode IN ('strict', 'balanced', 'broad')),
    status text NOT NULL DEFAULT 'queued' CHECK (status IN
        ('queued', 'running', 'awaiting_approval', 'completed', 'partial',
         'no_matches', 'failed', 'cancelled')),
    stage text NOT NULL DEFAULT 'Queued',
    processed integer NOT NULL DEFAULT 0,
    total integer NOT NULL DEFAULT 0,
    estimated_tokens integer NOT NULL DEFAULT 0,
    approved boolean NOT NULL DEFAULT false,
    cancel_requested boolean NOT NULL DEFAULT false,
    checkpoint jsonb NOT NULL DEFAULT '{}',
    markdown text,
    filename text,
    error text,
    revision integer NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS research_queue ON research_reports (queued_at)
    WHERE status = 'queued';
CREATE INDEX IF NOT EXISTS research_reuse ON research_reports (fingerprint, created_at DESC)
    WHERE status = 'completed';
