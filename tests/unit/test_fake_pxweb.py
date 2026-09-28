"""Pins the fake PXWeb's output to a real PSA response, so fake-driven tests stay honest."""

import httpx

from phcol.psa import cpi
from tests.support.fake_pxweb import FakePxWeb
from tests.support.fixtures import psa_fixture as fixture


def test_fake_response_parses_identically_to_real_psa_response() -> None:
    table = cpi.resolve_metadata(fixture("0012M4ACP22_metadata.json"))
    request_body = fixture("0012M4ACP22_data_sample.request.json")
    plan = cpi.plan_from_request(request_body, table)
    real = cpi.parse_part(fixture("0012M4ACP22_data_sample.json"), plan, table)

    fake = FakePxWeb()
    for o in real:
        c = o.cell
        fake.values[(c.geography_name, c.commodity_code, c.ref_year, c.ref_period)] = o.raw_value
    with httpx.Client(transport=fake.transport(), base_url="https://openstat.psa.gov.ph") as http:
        response = http.post(
            "/PXWeb/api/v1/en/DB/2M/PI/CPI/2018NEW/0012M4ACP22.px", content=request_body
        )

    assert sorted(cpi.parse_part(response.content, plan, table), key=lambda o: o.cell) == sorted(
        real, key=lambda o: o.cell
    )
