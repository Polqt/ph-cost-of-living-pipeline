import json
import logging

import pytest

from phcol.core.logs import configure_logging, log_context


def test_log_line_is_json_carrying_run_context(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    with log_context(run_id="run-123", dataset="psa_cpi_2018_newgeo"):
        logging.getLogger("phcol.test").info("payload_landed", extra={"bytes": 2070})
    logging.getLogger("phcol.test").info("outside_run")

    first, second = (json.loads(line) for line in capsys.readouterr().out.splitlines())
    assert first["event"] == "payload_landed"
    assert first["level"] == "INFO"
    assert first["run_id"] == "run-123"
    assert first["dataset"] == "psa_cpi_2018_newgeo"
    assert first["bytes"] == 2070
    assert "run_id" not in second
