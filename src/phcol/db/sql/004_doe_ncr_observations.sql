-- DOE NCR observations are source-measure values keyed by report period and source labels.
CREATE TABLE raw.doe_ncr_observation_version (
    version_id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    report_period_start  date NOT NULL,
    report_period_end    date NOT NULL,
    area_label_raw       text NOT NULL CHECK (area_label_raw <> ''),
    product_label_raw    text NOT NULL CHECK (product_label_raw <> ''),
    measure_label_raw    text NOT NULL CHECK (measure_label_raw <> ''),
    value                numeric CHECK (value > 0),
    unit                 text NOT NULL CHECK (unit = 'PHP/liter'),
    value_status         text NOT NULL CHECK (value_status IN ('available', 'not_available')),
    raw_value_token      text NOT NULL,
    first_seen_run_id    uuid NOT NULL REFERENCES raw.ingestion_run,
    last_seen_run_id     uuid NOT NULL REFERENCES raw.ingestion_run,
    superseded_by_run_id uuid REFERENCES raw.ingestion_run,
    CHECK (report_period_end >= report_period_start),
    CHECK ((value_status = 'available') = (value IS NOT NULL)),
    CHECK (
        (value_status = 'available' AND raw_value_token ~ '^\d+(\.\d{1,2})?$')
        OR (value_status = 'not_available' AND raw_value_token IN ('#N/A', ''))
    ),
    CHECK (superseded_by_run_id IS DISTINCT FROM first_seen_run_id),
    UNIQUE (
        report_period_start,
        report_period_end,
        area_label_raw,
        product_label_raw,
        measure_label_raw,
        first_seen_run_id
    )
);

CREATE UNIQUE INDEX doe_ncr_observation_version_one_current
    ON raw.doe_ncr_observation_version (
        report_period_start,
        report_period_end,
        area_label_raw,
        product_label_raw,
        measure_label_raw
    )
    WHERE superseded_by_run_id IS NULL;

COMMENT ON TABLE raw.doe_ncr_observation_version IS
    'Versioned DOE NCR COMMON PRICE observations. Grain: report period × DOE locality label × '
    'DOE fuel product/grade label × DOE measure label.';
COMMENT ON COLUMN raw.doe_ncr_observation_version.raw_value_token IS
    'Trimmed text extracted from the DOE cell; #N/A and blank indicate not_available.';
COMMENT ON COLUMN raw.doe_ncr_observation_version.unit IS
    'DOE-documented unit for NCR retail pump prices: Philippine pesos per liter.';
