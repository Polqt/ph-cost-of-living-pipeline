-- Separate database for integration tests, so tests can drop schemas freely
-- without touching local development data. Runs only on first volume init.
CREATE DATABASE phcol_test;
