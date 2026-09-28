import json

import pytest

from phcol.psa import cpi
from phcol.psa.client import OpenStatClient, new_http_client


@pytest.mark.live
def test_psa_cpi_metadata_and_one_cell() -> None:
    with new_http_client() as http:
        source = OpenStatClient(http)
        metadata = source.get(f"{cpi.FOLDER}/{cpi.TABLE_FILE}")
        table = cpi.resolve_metadata(metadata.body)
        year = table.years[-1]
        body = json.dumps(
            {
                "query": [
                    {
                        "code": cpi.GEO,
                        "selection": {
                            "filter": "item",
                            "values": [table.geography_codes["PHILIPPINES"]],
                        },
                    },
                    {
                        "code": cpi.COMMODITY,
                        "selection": {"filter": "item", "values": [table.commodity_codes["0"]]},
                    },
                    {
                        "code": cpi.YEAR,
                        "selection": {"filter": "item", "values": [table.year_codes[year]]},
                    },
                    {
                        "code": cpi.PERIOD,
                        "selection": {"filter": "item", "values": [table.period_codes["Jan"]]},
                    },
                ],
                "response": {"format": "json"},
            }
        ).encode()
        plan = cpi.plan_from_request(body, table)
        response = source.post(f"{cpi.FOLDER}/{cpi.TABLE_FILE}", body)

    (observation,) = cpi.parse_part(response.body, plan, table)
    assert observation.cell == cpi.Cell("PHILIPPINES", "0", int(year), "Jan")
