import json
from collections.abc import Callable
from typing import Any

import pytest

from phcol.core.errors import ContractViolation
from phcol.psa import cpi
from tests.support.fixtures import EXTRA_VARIABLE, psa_fixture

Meta = dict[str, Any]


def metadata(mutate: Callable[[Meta], None] | None = None) -> bytes:
    """Real metadata fixture, optionally mutated in-test (never a hand-written 'real' file)."""
    meta: Meta = json.loads(psa_fixture("0012M4ACP22_metadata.json").decode("utf-8-sig"))
    if mutate:
        mutate(meta)
    return json.dumps(meta).encode()


def variable(meta: Meta, code: str) -> Meta:
    return next(v for v in meta["variables"] if v["code"] == code)


def add_variable(meta: Meta) -> None:
    meta["variables"].append(dict(EXTRA_VARIABLE))


def rename_geolocation(meta: Meta) -> None:
    variable(meta, cpi.GEO)["code"] = "Geography"


def drop_period(meta: Meta) -> None:
    meta["variables"] = [v for v in meta["variables"] if v["code"] != cpi.PERIOD]


def rebase_title(meta: Meta) -> None:
    meta["title"] = meta["title"].replace("2018=100", "2024=100")


def drop_nir(meta: Meta) -> None:
    geo = variable(meta, cpi.GEO)
    i = geo["valueTexts"].index("..Negros Island Region (NIR)")
    del geo["values"][i], geo["valueTexts"][i]


def duplicate_geography(meta: Meta) -> None:
    geo = variable(meta, cpi.GEO)
    geo["values"].append("999")
    geo["valueTexts"].append("..National Capital Region (NCR)")


def bad_commodity_label(meta: Meta) -> None:
    variable(meta, cpi.COMMODITY)["valueTexts"][5] = "Rice without a code"


def spaced_commodity_label(meta: Meta) -> None:
    variable(meta, cpi.COMMODITY)["valueTexts"][5] = "Rice - x"  # " - " but no numeric code


def duplicate_commodity_code(meta: Meta) -> None:
    commodity = variable(meta, cpi.COMMODITY)
    commodity["values"].append("999")
    commodity["valueTexts"].append("01 - FOOD AGAIN")


def duplicate_positional_code(meta: Meta) -> None:
    geo = variable(meta, cpi.GEO)
    geo["values"].append(geo["values"][0])
    geo["valueTexts"].append("..Somewhere Else")


def bad_year(meta: Meta) -> None:
    variable(meta, cpi.YEAR)["valueTexts"][0] = "FY2018"


def extra_period(meta: Meta) -> None:
    period = variable(meta, cpi.PERIOD)
    period["values"].append("13")
    period["valueTexts"].append("Q1")


@pytest.mark.parametrize(
    ("mutate", "rule", "named"),
    [
        (add_variable, "variables", "Unit"),
        (rename_geolocation, "variables", "Geography"),
        (drop_period, "variables", "Period"),
        (rebase_title, "title", "2018=100"),
        (drop_nir, "scope_labels", "Negros Island Region (NIR)"),
        (duplicate_geography, "unique_labels", "National Capital Region (NCR)"),
        (bad_commodity_label, "commodity_label", "Rice without a code"),
        (spaced_commodity_label, "commodity_label", "Rice - x"),
        (duplicate_commodity_code, "unique_labels", "01"),
        (duplicate_positional_code, "unique_codes", "Geolocation"),
        (bad_year, "year_labels", "FY2018"),
        (extra_period, "period_labels", "Q1"),
    ],
)
def test_structural_metadata_breaks_fail_naming_the_offender(
    mutate: Callable[[Meta], None], rule: str, named: str
) -> None:
    with pytest.raises(ContractViolation) as e:
        cpi.resolve_metadata(metadata(mutate))

    assert e.value.rule == rule
    assert named in str(e.value)


def test_new_out_of_scope_label_is_only_a_warning() -> None:
    def add_province(meta: Meta) -> None:
        geo = variable(meta, cpi.GEO)
        geo["values"].append("120")
        geo["valueTexts"].append("....New Province")

    table = cpi.resolve_metadata(metadata(add_province))

    assert any("New Province" in w for w in table.warnings)


def test_real_metadata_has_no_warnings() -> None:
    assert cpi.resolve_metadata(metadata()).warnings == ()


def data_response(mutate: Callable[[Meta], None]) -> bytes:
    doc: Meta = json.loads(psa_fixture("0012M4ACP22_data_sample.json").decode("utf-8-sig"))
    mutate(doc)
    return b"\xef\xbb\xbf" + json.dumps(doc).encode()


def add_contents_column(doc: Meta) -> None:
    doc["columns"].append({"code": "Weight", "text": "Weight", "type": "c"})


def empty_data(doc: Meta) -> None:
    doc["data"] = []  # PXWeb's answer to an invalid selection, with HTTP 200


def duplicate_row(doc: Meta) -> None:
    doc["data"][1] = dict(doc["data"][0])


def unrequested_row(doc: Meta) -> None:
    doc["data"][0]["key"] = ["2", "0", "7", "0"]  # geography "2" (AONCR) was not requested


def undecodable_row(doc: Meta) -> None:
    doc["data"][0]["key"] = ["0", "0", "7"]


def missing_dimension_column(doc: Meta) -> None:
    doc["columns"] = [c for c in doc["columns"] if c["code"] != cpi.PERIOD]


@pytest.mark.parametrize(
    ("payload", "rule"),
    [
        (data_response(add_contents_column), "columns"),
        (data_response(missing_dimension_column), "columns"),
        (data_response(empty_data), "row_count"),
        (data_response(duplicate_row), "data_key"),
        (data_response(unrequested_row), "data_key"),
        (data_response(undecodable_row), "data_key"),
        (b'{"columns": [', "malformed_json"),
        (b"<html><body>404 - File or directory not found.</body></html>", "malformed_json"),
    ],
    ids=[
        "extra_contents_column",
        "missing_dimension",
        "empty_data",
        "duplicate_row",
        "unrequested_row",
        "undecodable_row",
        "truncated_json",
        "html",
    ],
)
def test_structural_data_breaks_fail(payload: bytes, rule: str) -> None:
    table = cpi.resolve_metadata(metadata())
    plan = cpi.plan_from_request(psa_fixture("0012M4ACP22_data_sample.request.json"), table)

    with pytest.raises(ContractViolation) as e:
        cpi.parse_part(payload, plan, table)

    assert e.value.rule == rule
