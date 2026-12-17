-- A null mode preserves the pre-review contract for existing queued and paused reports.
ALTER TABLE research_reports
    ADD COLUMN IF NOT EXISTS mode text CHECK (mode IN ('strict', 'balanced', 'broad')),
    ADD COLUMN IF NOT EXISTS thresholds jsonb,
    ADD COLUMN IF NOT EXISTS judgments jsonb;
