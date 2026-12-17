-- Keep only the identifiers needed to reject stale submissions and avoid reusing version numbers.
CREATE TABLE IF NOT EXISTS deleted_report_versions (
    submission_key uuid UNIQUE,
    fingerprint text,
    version integer,
    UNIQUE (fingerprint, version)
);
