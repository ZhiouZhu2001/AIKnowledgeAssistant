-- Array position is the original one-based PDF page number.
-- NULL preserves unknown totals for documents indexed before this migration.
ALTER TABLE documents ADD COLUMN IF NOT EXISTS page_outcomes text[];
