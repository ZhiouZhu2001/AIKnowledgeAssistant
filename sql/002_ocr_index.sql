ALTER TABLE documents
    ADD COLUMN IF NOT EXISTS ocr_indexed boolean NOT NULL DEFAULT false;


ALTER TABLE document_chunks
    ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'unknow'
    CHECK (source IN ('unknow', 'text', 'ocr'));