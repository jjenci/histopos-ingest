-- Raw lake + staging para recogida trazable y normalizacion versionada.
-- La regla de oro es que ningun agente escribe directamente en tablas canonicas:
-- primero deja evidencia raw y una propuesta en staging.

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;

CREATE TABLE raw.raw_sources (
    source_id              text         PRIMARY KEY,
    name                   text         NOT NULL,
    entity_scope           text         NOT NULL,
    data_scope             text         NOT NULL,
    territorial_level      text         NOT NULL,
    provider               text         NOT NULL,
    official_url           text         NOT NULL,
    access_method          text         NOT NULL,
    license                text         NOT NULL,
    attribution_required   boolean      NOT NULL DEFAULT true,
    update_frequency       text         NOT NULL,
    raw_format             text         NOT NULL,
    priority               smallint     NOT NULL CHECK (priority BETWEEN 1 AND 5),
    notes                  text         NOT NULL DEFAULT '',
    ingestion_status       text         NOT NULL DEFAULT 'candidate'
        CHECK (ingestion_status IN ('candidate', 'active', 'paused', 'retired')),
    created_at             timestamptz  NOT NULL DEFAULT now(),
    updated_at             timestamptz  NOT NULL DEFAULT now(),
    CHECK (btrim(source_id) <> ''),
    CHECK (official_url ~* '^https?://'),
    CHECK (btrim(license) <> ''),
    CHECK (
        ingestion_status <> 'active'
        OR (
            btrim(license) <> ''
            AND license !~* 'pendiente|unknown|desconocid'
        )
    )
);

CREATE TABLE raw.raw_documents (
    id                     uuid         PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id              text         NOT NULL REFERENCES raw.raw_sources(source_id),
    document_url           text         NOT NULL,
    title                  text         NOT NULL DEFAULT '',
    retrieved_at           timestamptz,
    access_method          text         NOT NULL,
    content_type           text,
    license_at_retrieval   text,
    attribution_text       text,
    robots_policy          text,
    terms_url              text,
    metadata               jsonb        NOT NULL DEFAULT '{}'::jsonb,
    created_at             timestamptz  NOT NULL DEFAULT now(),
    CHECK (document_url ~* '^https?://'),
    UNIQUE (source_id, document_url)
);

CREATE TABLE raw.raw_snapshots (
    id                     uuid         PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id            uuid         NOT NULL REFERENCES raw.raw_documents(id) ON DELETE CASCADE,
    snapshot_hash          char(64)     NOT NULL,
    content_size_bytes     bigint       NOT NULL CHECK (content_size_bytes >= 0),
    storage_uri            text         NOT NULL,
    fetched_at             timestamptz  NOT NULL DEFAULT now(),
    fetch_agent            text         NOT NULL,
    agent_kind             text         NOT NULL DEFAULT 'capturer'
        CHECK (agent_kind IN ('capturer', 'parser', 'ai_interpreter', 'publisher')),
    model_name             text,
    parser_version         text,
    prompt_version         text,
    http_status            integer,
    headers                jsonb        NOT NULL DEFAULT '{}'::jsonb,
    content_sample         text,
    created_at             timestamptz  NOT NULL DEFAULT now(),
    CHECK (snapshot_hash ~ '^[0-9a-f]{64}$'),
    UNIQUE (document_id, snapshot_hash)
);

CREATE TABLE raw.raw_license_evidence (
    id                     bigserial    PRIMARY KEY,
    source_id              text         NOT NULL REFERENCES raw.raw_sources(source_id),
    document_id            uuid         REFERENCES raw.raw_documents(id) ON DELETE SET NULL,
    evidence_url           text         NOT NULL,
    observed_at            timestamptz  NOT NULL DEFAULT now(),
    license_name           text         NOT NULL,
    license_text           text         NOT NULL,
    attribution_text       text,
    captured_by            text         NOT NULL,
    metadata               jsonb        NOT NULL DEFAULT '{}'::jsonb,
    CHECK (evidence_url ~* '^https?://'),
    CHECK (btrim(license_name) <> ''),
    CHECK (btrim(license_text) <> '')
);

CREATE TABLE staging.normalization_runs (
    id                     uuid         PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id              text         NOT NULL REFERENCES raw.raw_sources(source_id),
    snapshot_id            uuid         NOT NULL REFERENCES raw.raw_snapshots(id),
    run_kind               text         NOT NULL
        CHECK (run_kind IN ('parser', 'ai_mapping', 'manual_mapping', 'publisher')),
    agent_name             text         NOT NULL,
    model_name             text,
    prompt_version         text,
    parser_version         text,
    mapping_version        text         NOT NULL,
    input_hash             char(64)     NOT NULL,
    output_hash            char(64),
    status                 text         NOT NULL DEFAULT 'proposed'
        CHECK (status IN ('proposed', 'validated', 'rejected', 'published', 'failed')),
    decision_reason        text,
    validations            jsonb        NOT NULL DEFAULT '{}'::jsonb,
    started_at             timestamptz  NOT NULL DEFAULT now(),
    finished_at            timestamptz,
    CHECK (input_hash ~ '^[0-9a-f]{64}$'),
    CHECK (output_hash IS NULL OR output_hash ~ '^[0-9a-f]{64}$')
);

CREATE TABLE staging.normalization_artifacts (
    id                     uuid         PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id                 uuid         NOT NULL REFERENCES staging.normalization_runs(id) ON DELETE CASCADE,
    artifact_kind          text         NOT NULL
        CHECK (artifact_kind IN ('mapping', 'schema_proposal', 'parsed_rows', 'validation_report')),
    target_schema          text,
    target_table           text,
    artifact_version       text         NOT NULL,
    payload                jsonb        NOT NULL,
    payload_hash           char(64)     NOT NULL,
    confidence             numeric(5, 4) CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
    created_at             timestamptz  NOT NULL DEFAULT now(),
    CHECK (payload_hash ~ '^[0-9a-f]{64}$')
);

CREATE TABLE staging.normalized_records (
    id                     uuid         PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id              text         NOT NULL REFERENCES raw.raw_sources(source_id),
    snapshot_id            uuid         NOT NULL REFERENCES raw.raw_snapshots(id),
    run_id                 uuid         NOT NULL REFERENCES staging.normalization_runs(id) ON DELETE CASCADE,
    artifact_id            uuid         REFERENCES staging.normalization_artifacts(id) ON DELETE SET NULL,
    canonical_schema       text         NOT NULL,
    canonical_table        text         NOT NULL,
    canonical_key          text         NOT NULL,
    record_payload         jsonb        NOT NULL,
    source_pointer         jsonb        NOT NULL,
    validation_status      text         NOT NULL DEFAULT 'proposed'
        CHECK (validation_status IN ('proposed', 'valid', 'invalid', 'published')),
    validation_errors      jsonb        NOT NULL DEFAULT '[]'::jsonb,
    published_at           timestamptz,
    created_at             timestamptz  NOT NULL DEFAULT now(),
    CHECK (canonical_schema <> 'raw'),
    CHECK (canonical_schema <> 'staging')
);

CREATE TABLE staging.unmapped_raw_records (
    id                     uuid         PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id              text         NOT NULL REFERENCES raw.raw_sources(source_id),
    snapshot_id            uuid         NOT NULL REFERENCES raw.raw_snapshots(id),
    run_id                 uuid         REFERENCES staging.normalization_runs(id) ON DELETE SET NULL,
    reason                 text         NOT NULL,
    raw_pointer            jsonb        NOT NULL,
    sample_payload         jsonb        NOT NULL DEFAULT '{}'::jsonb,
    reviewed               boolean      NOT NULL DEFAULT false,
    created_at             timestamptz  NOT NULL DEFAULT now(),
    CHECK (btrim(reason) <> '')
);

CREATE INDEX ix_raw_sources_status_priority
    ON raw.raw_sources (ingestion_status, priority, source_id);
CREATE INDEX ix_raw_documents_source
    ON raw.raw_documents (source_id, created_at DESC);
CREATE INDEX ix_raw_snapshots_document_fetched
    ON raw.raw_snapshots (document_id, fetched_at DESC);
CREATE INDEX ix_raw_snapshots_hash
    ON raw.raw_snapshots (snapshot_hash);
CREATE INDEX ix_raw_license_evidence_source
    ON raw.raw_license_evidence (source_id, observed_at DESC);
CREATE INDEX ix_normalization_runs_snapshot
    ON staging.normalization_runs (snapshot_id, started_at DESC);
CREATE INDEX ix_normalization_runs_status
    ON staging.normalization_runs (status, started_at DESC);
CREATE INDEX ix_normalization_artifacts_run
    ON staging.normalization_artifacts (run_id, artifact_kind);
CREATE INDEX ix_normalized_records_trace
    ON staging.normalized_records (source_id, snapshot_id, run_id);
CREATE INDEX ix_normalized_records_target
    ON staging.normalized_records (canonical_schema, canonical_table, canonical_key);
CREATE INDEX ix_unmapped_raw_records_review
    ON staging.unmapped_raw_records (reviewed, source_id, created_at DESC);

COMMENT ON SCHEMA raw IS
    'Capturas originales, evidencias de licencia y snapshots inmutables de fuentes externas.';
COMMENT ON SCHEMA staging IS
    'Propuestas interpretadas por parsers/agentes antes de publicar en tablas canonicas.';
COMMENT ON TABLE raw.raw_sources IS
    'Catalogo de fuentes con licencia, metodo de acceso y prioridad de Fase 1.';
COMMENT ON TABLE staging.normalized_records IS
    'Registros normalizados propuestos; cada fila enlaza a fuente, snapshot raw y run.';
