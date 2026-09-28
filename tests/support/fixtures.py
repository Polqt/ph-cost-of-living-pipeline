from pathlib import Path

PSA_FIXTURES = Path(__file__).parents[1] / "fixtures" / "psa"


def psa_fixture(name: str) -> bytes:
    """Byte-exact captured PSA payload (see tests/fixtures/psa/README.md)."""
    return (PSA_FIXTURES / name).read_bytes()


# A metadata variable PSA does not send today; adding it changes the grain (contract: fail).
EXTRA_VARIABLE = {"code": "Unit", "text": "Unit", "values": ["0"], "valueTexts": ["Index"]}
