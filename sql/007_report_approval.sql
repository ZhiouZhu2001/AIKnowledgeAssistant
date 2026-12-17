ALTER TABLE research_reports
    ADD COLUMN IF NOT EXISTS usage jsonb,
    ADD COLUMN IF NOT EXISTS candidate_count integer,
    ADD COLUMN IF NOT EXISTS decision text CHECK (decision IN ('approved', 'cancelled')),
    ADD COLUMN IF NOT EXISTS projection jsonb,
    ADD COLUMN IF NOT EXISTS checkpoint jsonb;

ALTER TABLE research_reports
    DROP CONSTRAINT IF EXISTS research_reports_status_check,
    ADD CONSTRAINT research_reports_status_check
        CHECK (status IN ('queued', 'running', 'awaiting_approval', 'cancelled',
                          'completed', 'no_matches', 'partial', 'failed'));
