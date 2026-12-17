ALTER TABLE research_reports ADD COLUMN IF NOT EXISTS submission_key uuid;
CREATE UNIQUE INDEX IF NOT EXISTS report_submission_key ON research_reports (submission_key);

ALTER TABLE research_reports
    ADD COLUMN IF NOT EXISTS stage text,
    ADD COLUMN IF NOT EXISTS completed_count integer,
    ADD COLUMN IF NOT EXISTS total_count integer,
    DROP CONSTRAINT IF EXISTS research_reports_status_check,
    ADD CONSTRAINT research_reports_status_check
        CHECK (status IN ('queued', 'running', 'awaiting_approval', 'cancelled', 'completed', 'no_matches', 'partial', 'failed'));

UPDATE research_reports SET stage = 'Queued', completed_count = 0, total_count = 3
WHERE status = 'queued' AND stage IS NULL;
