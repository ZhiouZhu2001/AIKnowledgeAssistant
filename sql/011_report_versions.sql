ALTER TABLE research_reports
    ADD COLUMN IF NOT EXISTS manifest jsonb,
    ADD COLUMN IF NOT EXISTS evidence jsonb,
    ADD COLUMN IF NOT EXISTS fingerprint text,
    ADD COLUMN IF NOT EXISTS version integer;

CREATE UNIQUE INDEX IF NOT EXISTS research_report_versions
    ON research_reports (fingerprint, version) WHERE fingerprint IS NOT NULL;
