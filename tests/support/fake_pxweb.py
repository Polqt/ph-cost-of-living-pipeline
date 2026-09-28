"""Fake PSA OpenSTAT (PXWeb v1) for tests, served through httpx.MockTransport.

- GET folder listing / table metadata -> the REAL captured fixture bytes.
- POST data query -> a response generated in PXWeb `json` shape for the requested selection,
  including real quirks: UTF-8 BOM, 13-decimal padding, `..`, and 200 + empty data for
  unknown codes. Values come from `values` (tests mutate it), else a deterministic default.

Deliberately decodes codes itself (not via phcol code) so tests can't pass by construction.
Its output format is pinned against a real PSA response in tests/unit/test_fake_pxweb.py.
"""

import itertools
import json

import httpx

from tests.support.fixtures import PSA_FIXTURES as FIXTURES

FOLDER_PATH = "/PXWeb/api/v1/en/DB/2M/PI/CPI/2018NEW"
TABLE_PATH = f"{FOLDER_PATH}/0012M4ACP22.px"

Key = tuple[str, str, int, str]  # (geography name, commodity code, year, period) in labels


def default_value(key: Key) -> str:
    geo, commodity, year, period = key
    tenths = (len(geo) + int(commodity) * 7 + (year - 2018) * 13 + len(period)) % 10
    return f"{100 + year - 2018}.{tenths}000000000000"


class FakePxWeb:
    def __init__(self) -> None:
        self.listing = (FIXTURES / "2018NEW_listing.json").read_bytes()
        self.metadata = (FIXTURES / "0012M4ACP22_metadata.json").read_bytes()
        self.values: dict[Key, str] = {}
        self.data_override: bytes | None = None  # served verbatim for every data POST
        self.data_faults: list[httpx.Response | Exception | None] = []  # one outcome per data POST
        self.requests: list[httpx.Request] = []
        self._columns = json.loads(
            (FIXTURES / "0012M4ACP22_data_sample.json").read_bytes().decode("utf-8-sig")
        )["columns"]

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if request.method == "GET" and path == FOLDER_PATH:
            return httpx.Response(200, content=self.listing, headers=_json_headers())
        if request.method == "GET" and path == TABLE_PATH:
            return httpx.Response(200, content=self.metadata, headers=_json_headers())
        if request.method == "POST" and path == TABLE_PATH:
            if self.data_faults:
                fault = self.data_faults.pop(0)
                if isinstance(fault, Exception):
                    raise fault
                if fault is not None:
                    return fault
            body = (
                self.data_override
                if self.data_override is not None
                else self._data(request.content)
            )
            return httpx.Response(200, content=body, headers=_json_headers())
        return httpx.Response(404, content=b"<html>404 - File or directory not found.</html>")

    def _data(self, body: bytes) -> bytes:
        meta = json.loads(self.metadata.decode("utf-8-sig"))
        labels = {
            v["code"]: dict(zip(v["values"], v["valueTexts"], strict=True))
            for v in meta["variables"]
        }
        order = [v["code"] for v in meta["variables"]]
        selected: dict[str, list[str]] = {}
        for q in json.loads(body)["query"]:
            sel = q["selection"]
            codes = list(labels[q["code"]]) if sel["filter"] == "all" else sel["values"]
            selected[q["code"]] = [
                c for c in codes if c in labels[q["code"]]
            ]  # PXWeb drops unknown codes

        rows = []
        for combo in itertools.product(*(selected.get(var, []) for var in order)):
            geo, commodity, year, period = (
                labels[var][c] for var, c in zip(order, combo, strict=True)
            )
            key: Key = (geo.lstrip(".").strip(), commodity.partition(" - ")[0], int(year), period)
            value = self.values.get(key, default_value(key))
            rows.append({"key": list(combo), "values": [value]})
        doc = {"columns": self._columns, "comments": [], "data": rows}
        return b"\xef\xbb\xbf" + json.dumps(doc).encode()


def _json_headers() -> dict[str, str]:
    return {"Content-Type": "application/json; charset=utf-8"}
