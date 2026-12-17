-- Existing queued and approved jobs must not acquire new model costs after an upgrade.
ALTER TABLE research_reports
    ADD COLUMN IF NOT EXISTS language text CHECK (language IN ('auto', 'en', 'es')),
    ADD COLUMN IF NOT EXISTS report_language text CHECK (report_language IN ('en', 'es'));
