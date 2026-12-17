ALTER TABLE research_reports
    ADD COLUMN IF NOT EXISTS attempt integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS recovery jsonb NOT NULL DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS cancel_requested boolean NOT NULL DEFAULT false,
    DROP CONSTRAINT IF EXISTS research_reports_status_check,
    ADD CONSTRAINT research_reports_status_check CHECK (status IN
        ('queued', 'running', 'awaiting_approval', 'cancelled', 'partial', 'completed', 'no_matches', 'failed'));
