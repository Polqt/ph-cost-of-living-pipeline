from pathlib import Path

PSA_FIXTURES = Path(__file__).parents[1] / "fixtures" / "psa"


def psa_fixture(name: str) -> bytes:
    """Byte-exact captured PSA payload (see tests/fixtures/psa/README.md)."""
    return (PSA_FIXTURES / name).read_bytes()
