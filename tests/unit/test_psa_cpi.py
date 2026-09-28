from decimal import Decimal

import pytest

from phcol.core.errors import InvalidRequest
from phcol.psa import cpi
from tests.support.fixtures import psa_fixture as fixture


def test_metadata_resolves_scope_labels_to_positional_codes() -> None:
    table = cpi.resolve_metadata(fixture("0012M4ACP22_metadata.json"))

    # NIR is appended at the end of the list, not in hierarchy order (M1A hazard 1).
    assert table.geography_codes["Negros Island Region (NIR)"] == "115"
    assert table.geography_codes["PHILIPPINES"] == "0"
    assert table.commodity_codes["01"] == "1"
    assert table.years == ["2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025", "2026"]
    assert set(table.geography_codes) == set(cpi.GEOGRAPHIES)
    assert set(table.commodity_codes) == set(cpi.COMMODITY_CODES)


def test_plans_cover_scope_exactly_once_within_cell_limit() -> None:
    table = cpi.resolve_metadata(fixture("0012M4ACP22_metadata.json"))

    plans = cpi.plan_queries(table, ["2025", "2026"])

    assert all(len(p.cells) <= 1000 for p in plans)
    all_cells = [c for p in plans for c in p.cells]
    assert len(all_cells) == len(set(all_cells)) == 20 * 14 * 2 * 13
    assert {c.ref_period for c in all_cells} == {*cpi.MONTHS, "Ave"}
    assert {c.ref_year for c in all_cells} == {2025, 2026}


def test_plan_can_be_rebuilt_from_its_request_body() -> None:
    table = cpi.resolve_metadata(fixture("0012M4ACP22_metadata.json"))
    plan = cpi.plan_queries(table, ["2026"])[0]

    assert cpi.plan_from_request(plan.body, table) == plan


def test_real_response_normalizes_to_observations() -> None:
    table = cpi.resolve_metadata(fixture("0012M4ACP22_metadata.json"))
    plan = cpi.plan_from_request(fixture("0012M4ACP22_data_sample.request.json"), table)

    observations = cpi.parse_part(fixture("0012M4ACP22_data_sample.json"), plan, table)

    assert len(observations) == 104  # 2 geos x 2 commodities x 2 years x 13 periods
    by_cell = {o.cell: o for o in observations}
    jan = by_cell[cpi.Cell("PHILIPPINES", "0", 2025, "Jan")]
    assert jan.value == Decimal("128.4")  # source sends "128.4000000000000"
    assert jan.value_status == "available"
    assert jan.raw_value == "128.4000000000000"
    assert jan.commodity_name == "ALL ITEMS"
    assert jan.geography_label_raw == "PHILIPPINES"
    ncr = by_cell[cpi.Cell("National Capital Region (NCR)", "01", 2026, "Sep")]
    assert ncr.value is None  # ".." = data not available (not yet published)
    assert ncr.value_status == "not_available"
    assert ncr.geography_label_raw == "..National Capital Region (NCR)"


ALL_YEARS = ["2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025", "2026"]


def test_scope_is_2026_onward_by_default() -> None:
    assert cpi.years_in_scope(ALL_YEARS, start=None, end=None) == ["2026"]
    assert cpi.years_in_scope([*ALL_YEARS, "2027"], start="2026-03", end=None) == ["2026", "2027"]


def test_start_before_2026_is_rejected() -> None:
    with pytest.raises(InvalidRequest, match="2026"):
        cpi.years_in_scope(ALL_YEARS, start="2025-12", end=None)


@pytest.mark.parametrize(
    ("start", "end"),
    [("2026-13", None), ("2026-1", None), ("nonsense", None), ("2026-02", "2026-01")],
)
def test_invalid_ranges_fail_before_metadata_resolution(start: str, end: str | None) -> None:
    with pytest.raises(InvalidRequest):
        cpi.validate_range(start, end)


def test_end_after_latest_year_is_clamped() -> None:
    assert cpi.years_in_scope(["2026", "2027"], "2026-01", "2030-12") == ["2026", "2027"]
