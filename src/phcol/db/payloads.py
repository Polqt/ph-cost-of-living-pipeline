"""Database metadata for immutable source payloads held in raw storage."""

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class PayloadRow:
    file_name: str
    kind: str
    uri: str
    sha256: str
    size_bytes: int
    http_status: int | None
    fetched_at: datetime | None
