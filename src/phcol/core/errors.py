from typing import ClassVar


class PipelineError(Exception):
    error_class: ClassVar[str] = "internal_error"


class InvalidRequest(PipelineError):
    error_class = "invalid_request"


class SourceUnavailable(PipelineError):
    """Transient failures (timeout, reset, 429, 5xx) persisted past the retry budget."""

    error_class = "source_unavailable"


class SourceRejected(PipelineError):
    """The source refused the request (4xx or another non-retryable status); not retried."""

    error_class = "source_rejected"


class SourceBlocked(PipelineError):
    """A bot challenge (Cloudflare) answered instead of the source; not retried."""

    error_class = "source_blocked"


class ContractViolation(PipelineError):
    """Source payload broke the documented contract (docs/data/sources/psa.md)."""

    error_class = "contract_violation"

    def __init__(self, rule: str, detail: str) -> None:
        super().__init__(f"[{rule}] {detail}")
        self.rule = rule


class LandingError(PipelineError):
    error_class = "landing_failed"


class StorageUnavailable(LandingError):
    error_class = "storage_unavailable"


class ImmutableObjectCollision(LandingError):
    error_class = "immutable_collision"


class LandingIncomplete(LandingError):
    error_class = "landing_incomplete"


class LandingIntegrityError(LandingError):
    error_class = "landing_integrity_error"


class InvalidManifest(LandingError):
    error_class = "invalid_manifest"


class QuarantineThresholdExceeded(PipelineError):
    error_class = "quarantine_threshold"
