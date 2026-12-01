"""Command-line entry point. Exit codes: 0 ok, 1 command failed, 2 usage/configuration error."""

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from phcol.core.errors import InvalidRequest
from phcol.core.logs import configure_logging
from phcol.core.settings import SettingsError, load_settings
from phcol.db.migrate import migrate
from phcol.doe import DATASET as DOE_DATASET
from phcol.doe import ncr_client as doe_http
from phcol.pipeline import doe as doe_pipeline
from phcol.pipeline.ingest import ingest, replay
from phcol.pipeline.migration import (
    MigrationRecord,
    discover_filesystem_runs,
    migrate_landing,
    write_migration_report,
)
from phcol.pipeline.storage import (
    FilesystemRawStorage,
    RawStorage,
    S3RawStorage,
    storage_for_uri,
    storage_from_settings,
)
from phcol.psa import cpi
from phcol.psa.client import new_http_client

EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2

log = logging.getLogger(__name__)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="phcol")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="apply pending database migrations")
    ingest_cmd = commands.add_parser(
        "ingest", help="fetch, land, validate and load a dataset (scheduled runs and backfills)"
    )
    ingest_cmd.add_argument("--dataset", required=True, choices=[cpi.DATASET, DOE_DATASET])
    ingest_cmd.add_argument(
        "--start", help="start month, YYYY-MM (PSA widens to whole years; DOE uses it inclusively)"
    )
    ingest_cmd.add_argument(
        "--end", help="end month, YYYY-MM (PSA widens to whole years; DOE uses it inclusively)"
    )
    ingest_cmd.add_argument("--month", help="DOE report month, YYYY-MM (DOE NCR only)")
    replay_cmd = commands.add_parser(
        "replay", help="rebuild raw from a landing; for rebuilding, not rewinding"
    )
    replay_cmd.add_argument(
        "--run-uri",
        "--run-dir",
        dest="run_uri",
        required=True,
        help="completed file:// or s3:// landing URI (or a legacy local path)",
    )
    replay_cmd.add_argument(
        "--dataset",
        choices=[cpi.DATASET, DOE_DATASET],
        default=cpi.DATASET,
        help="dataset to replay (default: PSA CPI)",
    )
    migration_cmd = commands.add_parser(
        "migrate-landings", help="copy verified historical landings to AWS S3 without source calls"
    )
    migration_cmd.add_argument("--target-bucket", required=True)
    migration_cmd.add_argument("--target-region")
    migration_cmd.add_argument("--source-root", type=Path)
    migration_cmd.add_argument(
        "--source-s3",
        action="store_true",
        help="inventory the S3 source bucket configured in settings; requires s3:ListBucket",
    )
    migration_cmd.add_argument(
        "--report", type=Path, default=Path("data/landing-migration.csv")
    )
    args = parser.parse_args(argv)

    configure_logging()
    try:
        settings = load_settings()
    except SettingsError as e:
        print(f"phcol: {e}", file=sys.stderr)  # usage error for a human, not a pipeline event
        return EXIT_USAGE

    try:
        if args.command == "migrate":
            migrate(settings.database_url.get_secret_value())
        elif args.command == "ingest":
            if args.dataset == cpi.DATASET:
                if args.month is not None:
                    raise InvalidRequest("--month is only valid for DOE NCR ingestion")
                cpi.validate_range(args.start, args.end)
                storage = storage_from_settings(settings)
                with new_http_client() as http:
                    ingest(
                        args.dataset,
                        start=args.start,
                        end=args.end,
                        database_url=settings.database_url.get_secret_value(),
                        landing_root=settings.landing_root,
                        http=http,
                        storage=storage,
                    )
            else:
                if args.month is not None:
                    if args.start is not None or args.end is not None:
                        raise InvalidRequest("DOE NCR ingestion accepts --month or --start/--end")
                    doe_start = doe_end = args.month
                elif args.start is not None and args.end is not None:
                    doe_start, doe_end = args.start, args.end
                else:
                    raise InvalidRequest("DOE NCR ingestion requires --month or both --start/--end")
                storage = storage_from_settings(settings)
                with doe_http.new_http_client() as http:
                    doe_http_client = doe_http.DoeNcrClient(http)
                    if args.month is not None:
                        doe_pipeline.ingest(
                            month=doe_start,
                            database_url=settings.database_url.get_secret_value(),
                            storage=storage,
                            http=doe_http_client,
                        )
                    else:
                        doe_pipeline.ingest_range(
                            start_month=doe_start,
                            end_month=doe_end,
                            database_url=settings.database_url.get_secret_value(),
                            storage=storage,
                            http=doe_http_client,
                        )
        elif args.command == "replay":
            location = args.run_uri
            if not location.startswith(("file://", "s3://")):
                location = Path(location).resolve().as_uri()
            storage = storage_for_uri(location, settings)
            if args.dataset == DOE_DATASET:
                doe_pipeline.replay(
                    location, database_url=settings.database_url.get_secret_value(), storage=storage
                )
            else:
                replay(
                    location, database_url=settings.database_url.get_secret_value(), storage=storage
                )
        elif args.command == "migrate-landings":
            if args.source_s3:
                s3_source = S3RawStorage.from_settings(settings)
                source: RawStorage = s3_source
                source_root = None
                run_uris = s3_source.list_run_uris()
            else:
                source_root = args.source_root or settings.landing_root
                source = FilesystemRawStorage(source_root)
                run_uris = discover_filesystem_runs(source_root)
            destination = S3RawStorage.from_aws_config(
                bucket=args.target_bucket,
                region=args.target_region or settings.object_storage_region,
            )
            records: list[MigrationRecord] = []
            for run_uri in run_uris:
                records.extend(migrate_landing(source, source_root, destination, run_uri))
            write_migration_report(args.report, records)
            log.info(
                "landing_migration_finished",
                extra={
                    "report": str(args.report),
                    "run_count": len(run_uris),
                    "object_count": len(records),
                    "unmigrated_count": sum(record.status != "migrated" for record in records),
                },
            )
            if any(record.status != "migrated" for record in records):
                return EXIT_FAILED
    except InvalidRequest as e:
        print(f"phcol: {e}", file=sys.stderr)
        return EXIT_USAGE
    except Exception as e:
        # Class name only: driver messages can echo connection details.
        log.exception("command_failed", extra={"command": args.command, "error": type(e).__name__})
        return EXIT_FAILED
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
