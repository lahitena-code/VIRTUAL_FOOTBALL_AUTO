PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS result_observation_sources (
    source_occurrence_id TEXT PRIMARY KEY,

    result_observation_id TEXT NOT NULL
        REFERENCES result_observations(result_observation_id),

    source_batch_id TEXT NOT NULL
        REFERENCES import_batches(batch_id),

    source_filename TEXT NOT NULL,

    har_entry_index INTEGER NOT NULL
        CHECK (har_entry_index >= 1),

    tournament_index INTEGER NOT NULL
        CHECK (tournament_index >= 0),

    event_index INTEGER NOT NULL
        CHECK (event_index >= 0),

    source_event_sha256 TEXT NOT NULL,

    created_at_utc TEXT NOT NULL
        DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),

    UNIQUE(
        result_observation_id,
        source_batch_id,
        har_entry_index,
        tournament_index,
        event_index
    )
);

CREATE INDEX IF NOT EXISTS idx_result_sources_observation
ON result_observation_sources(result_observation_id);

CREATE INDEX IF NOT EXISTS idx_result_sources_batch
ON result_observation_sources(source_batch_id);

CREATE TRIGGER IF NOT EXISTS trg_result_source_no_update
BEFORE UPDATE ON result_observation_sources
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable result source provenance: UPDATE forbidden'
    );
END;

CREATE TRIGGER IF NOT EXISTS trg_result_source_no_delete
BEFORE DELETE ON result_observation_sources
BEGIN
    SELECT RAISE(
        ABORT,
        'immutable result source provenance: DELETE forbidden'
    );
END;
