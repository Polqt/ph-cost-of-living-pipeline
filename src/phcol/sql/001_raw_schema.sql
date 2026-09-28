-- The raw schema itself is created by the migration runner's bootstrap (it also holds
-- raw.schema_migration). This first migration documents its contract.
COMMENT ON SCHEMA raw IS
    'Source-fidelity layer: ingestion runs, landed payload references, versioned source observations, quarantine. Written only by the phcol ingestion code; dbt reads from here.';
