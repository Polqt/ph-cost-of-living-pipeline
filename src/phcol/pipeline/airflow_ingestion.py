"""Small Airflow adapter for the existing PSA CPI ingest application boundary."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, cast
from uuid import UUID

if TYPE_CHECKING:
    import httpx

    from phcol.core.settings import Settings


def ingestion_bounds_from_params(
    params: Mapping[str, object] | None,
) -> tuple[str | None, str | None]:
    """Return resolved Airflow bounds without applying source-specific validation."""
    if params is None:
        return None, None
    return cast(str | None, params.get("start")), cast(str | None, params.get("end"))


def run_psa_ingestion(
    *,
    run_id: UUID | None = None,
    start: str | None = None,
    end: str | None = None,
    settings: Settings | None = None,
    transport: httpx.BaseTransport | None = None,
) -> str:
    """Build configured clients, run the application ingest path, and return its run ID."""
    from phcol.core.settings import load_settings
    from phcol.pipeline.ingest import ingest
    from phcol.pipeline.storage import storage_from_settings
    from phcol.psa import cpi
    from phcol.psa.client import new_http_client

    configured = settings if settings is not None else load_settings()
    storage = storage_from_settings(configured)
    with new_http_client(transport=transport) as http:
        result = ingest(
            cpi.DATASET,
            start=start,
            end=end,
            database_url=configured.database_url.get_secret_value(),
            landing_root=configured.landing_root,
            http=http,
            storage=storage,
            run_id=run_id,
        )
    return str(result.run_id)
