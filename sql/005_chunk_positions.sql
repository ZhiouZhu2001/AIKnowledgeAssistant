-- Zero-based character offsets within each original page. Older positions are unknown.
ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS start_char integer CHECK (start_char >= 0);
