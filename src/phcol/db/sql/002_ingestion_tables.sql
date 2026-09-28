-- Four identities, four tables (ADR-003):
--   ingestion event      -> raw.ingestion_run
--   raw payload identity -> raw.source_payload
--   business identity + source record version -> raw.psa_cpi_observation_version
--   rejected cells       -> raw.quarantine

CREATE TABLE raw.ingestion_run (
    run_id                 uuid PRIMARY KEY,
    dataset                text NOT NULL,
    mode                   text NOT NULL CHECK (mode IN ('ingest', 'replay')),
    replay_of_run_id       uuid REFERENCES raw.ingestion_run,
    requested_start        text CHECK (requested_start ~ '^\d{4}-\d{2}$'),
    requested_end          text CHECK (requested_end ~ '^\d{4}-\d{2}$'),
    resolved_years         smallint[],
    status                 text NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    started_at             timestamptz NOT NULL DEFAULT now(),
    finished_at            timestamptz,
    landing_uri            text,
    source_table_updated   text,
    requests_made          integer CHECK (requests_made >= 0),
    cells_received         integer CHECK (cells_received >= 0),
    versions_inserted      integer CHECK (versions_inserted >= 0),
    versions_superseded    integer CHECK (versions_superseded >= 0),
    observations_unchanged integer CHECK (observations_unchanged >= 0),
    cells_quarantined      integer CHECK (cells_quarantined >= 0),
    error_class            text,
    error_message          text,
    CHECK ((status = 'running') = (finished_at IS NULL)),
    CHECK ((status = 'failed') = (error_class IS NOT NULL)),
    CHECK ((mode = 'replay') = (replay_of_run_id IS NOT NULL))
);

CREATE TABLE raw.source_payload (
    run_id      uuid NOT NULL REFERENCES raw.ingestion_run,
    file_name   text NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('listing', 'metadata', 'request', 'data')),
    uri         text NOT NULL,
    sha256      text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    size_bytes  bigint NOT NULL CHECK (size_bytes >= 0),
    http_status integer,
    fetched_at  timestamptz,
    PRIMARY KEY (run_id, file_name)
);

CREATE TABLE raw.psa_cpi_observation_version (
    version_id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- business identity
    source_table_id      text NOT NULL,
    geography_name       text NOT NULL,
    commodity_code       text NOT NULL,
    ref_year             smallint NOT NULL CHECK (ref_year BETWEEN 1900 AND 2100),
    ref_period           text NOT NULL CHECK (ref_period IN
        ('Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec','Ave')),
    -- observed value (numeric equality ignores decimal padding, matching Python Decimal)
    value                numeric CHECK (value > 0),
    value_status         text NOT NULL CHECK (value_status IN ('available', 'not_available')),
    raw_value            text NOT NULL,
    geography_label_raw  text NOT NULL,
    commodity_label_raw  text NOT NULL,
    commodity_name       text NOT NULL,
    -- source record version: which runs observed it
    first_seen_run_id    uuid NOT NULL REFERENCES raw.ingestion_run,
    last_seen_run_id     uuid NOT NULL REFERENCES raw.ingestion_run,
    superseded_by_run_id uuid REFERENCES raw.ingestion_run,
    CHECK ((value_status = 'available') = (value IS NOT NULL)),
    CHECK (superseded_by_run_id IS DISTINCT FROM first_seen_run_id),
    UNIQUE (source_table_id, geography_name, commodity_code, ref_year, ref_period, first_seen_run_id)
);

-- The invariant: at most one current version per business key.
CREATE UNIQUE INDEX psa_cpi_observation_version_one_current
    ON raw.psa_cpi_observation_version
       (source_table_id, geography_name, commodity_code, ref_year, ref_period)
    WHERE superseded_by_run_id IS NULL;

CREATE TABLE raw.quarantine (
    quarantine_id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id          uuid NOT NULL REFERENCES raw.ingestion_run,
    file_name       text NOT NULL,
    rule            text NOT NULL,
    reason          text NOT NULL,
    source_table_id text,
    geography_name  text,
    commodity_code  text,
    ref_year        smallint,
    ref_period      text,
    raw_record      jsonb NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);
