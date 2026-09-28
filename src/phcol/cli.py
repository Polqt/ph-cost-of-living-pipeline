"""Command-line entry point. Exit codes: 0 ok, 1 command failed, 2 usage/configuration error."""

import argparse
import logging
import sys
from collections.abc import Sequence

from phcol.core.logs import configure_logging
from phcol.core.settings import SettingsError, load_settings
from phcol.db.migrate import migrate

EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2

log = logging.getLogger(__name__)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="phcol")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="apply pending database migrations")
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
    except Exception as e:
        # Class name only: driver messages can echo connection details.
        log.exception("command_failed", extra={"command": args.command, "error": type(e).__name__})
        return EXIT_FAILED
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
