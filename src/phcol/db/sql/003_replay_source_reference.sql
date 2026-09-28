-- A replay may rebuild an empty database, so its source run may live in another database.
ALTER TABLE raw.ingestion_run DROP CONSTRAINT IF EXISTS ingestion_run_replay_of_run_id_fkey;
DO $$
DECLARE check_name text;
BEGIN
    SELECT c.conname INTO check_name
    FROM pg_constraint c
    WHERE c.conrelid = 'raw.ingestion_run'::regclass
      AND c.contype = 'c'
      AND pg_get_constraintdef(c.oid) LIKE '%replay_of_run_id%';
    IF check_name IS NOT NULL THEN
        EXECUTE format('ALTER TABLE raw.ingestion_run DROP CONSTRAINT %I', check_name);
    END IF;
END $$;

ALTER TABLE raw.ingestion_run
    ADD CONSTRAINT ingestion_run_succeeded_replay_has_source
    CHECK (status <> 'succeeded' OR mode <> 'replay' OR replay_of_run_id IS NOT NULL);
