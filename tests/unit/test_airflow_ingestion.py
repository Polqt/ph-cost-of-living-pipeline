from phcol.pipeline.airflow_ingestion import ingestion_bounds_from_params


def test_scheduled_run_without_manual_params_uses_full_snapshot_bounds() -> None:
    assert ingestion_bounds_from_params(None) == (None, None)
    assert ingestion_bounds_from_params({}) == (None, None)


def test_manual_params_are_forwarded_unchanged() -> None:
    params = {"start": "2026-02", "end": "2026-04", "operator_note": "retry"}

    assert ingestion_bounds_from_params(params) == ("2026-02", "2026-04")
