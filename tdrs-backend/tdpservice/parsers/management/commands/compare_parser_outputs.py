"""Generate read-only TANF Section 1 parser parity reports on demand."""

import json
import re
from argparse import ArgumentParser
from datetime import date, datetime, time, timezone as datetime_timezone
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError
from django.utils import timezone

from tdpservice.parsers.parity import (
    ErrorDifferenceRule, ReportSelection, load_error_rules, render_json, render_text,
)
from tdpservice.parsers.parity_snapshots import generate_report


def _midnight(value: str) -> datetime:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("Submission dates must use YYYY-MM-DD")
    zone = timezone.get_default_timezone()
    boundary = datetime.combine(date.fromisoformat(value), time.min, tzinfo=zone)
    restored = boundary.astimezone(datetime_timezone.utc).astimezone(zone)
    if restored.replace(tzinfo=None) != boundary.replace(tzinfo=None) or boundary.utcoffset() != boundary.replace(fold=1).utcoffset():
        raise ValueError("The selected timezone has an ambiguous or nonexistent midnight")
    return boundary


def _selection(options: dict[str, Any]) -> ReportSelection:
    start, end = options["submitted_from"], options["submitted_before"]
    ids = tuple(options["datafile_id"] or ())
    if ids and (start is not None or end is not None):
        raise ValueError("Use either submission dates or file IDs, not both")
    if ids:
        return ReportSelection(file_ids=ids)
    if start is None or end is None:
        raise ValueError("Supply both --submitted-from and --submitted-before, or --datafile-id")
    return ReportSelection(_midnight(start), _midnight(end), str(timezone.get_default_timezone()))


class Command(BaseCommand):
    """Compare current stored Python/Go-shadow results for selected submissions."""

    help = (
        "Compare TANF Section 1 Python and Go shadow outputs without changing data. "
        "Select uploads using --submitted-from/--submitted-before (exclusive end), "
        "or repeat --datafile-id. Dates use the configured Django timezone."
    )
    requires_system_checks = []

    def add_arguments(self, parser: ArgumentParser) -> None:
        """Require explicit selection while retaining targeted investigation mode."""
        parser.add_argument("--submitted-from", help="Inclusive upload date, YYYY-MM-DD")
        parser.add_argument("--submitted-before", help="Exclusive upload date, YYYY-MM-DD")
        parser.add_argument("--datafile-id", action="append", type=int, help="Explicit file ID; may be repeated")
        parser.add_argument("--format", choices=("text", "json"), default="text")
        parser.add_argument("--max-differences", type=int, default=100, help="Maximum retained details per file; counts are never limited")
        parser.add_argument("--known-differences", type=Path, help="Explicitly reviewed JSON error-difference policy")
        parser.add_argument("--show-values", action="store_true", help="Reveal sensitive values; use only with approved local data")

    def handle(self, *args: Any, **options: Any) -> None:
        """Print the report and preserve distinct actual command exit outcomes."""
        try:
            selection = _selection(options)
            if options["max_differences"] < 0:
                raise ValueError("--max-differences must be nonnegative")
        except (ValueError, OverflowError) as exc:
            raise CommandError(str(exc), returncode=2) from None
        rules = self._rules(options["known_differences"])
        if options["show_values"]:
            self.stderr.write("WARNING: Raw sensitive values are enabled. Use only with approved local data.")
        try:
            report = generate_report(selection, rules=rules, detail_limit=options["max_differences"])
            renderer = render_json if options["format"] == "json" else render_text
            output = renderer(report, show_values=options["show_values"])
        except (DatabaseError, ValueError, TypeError, OverflowError):
            # Database exceptions may embed SQL parameters containing sensitive data.
            raise CommandError("Unable to compare parser outputs safely; check database access and stored data.", returncode=2) from None
        self.stdout.write(output)
        if report.exit_code:
            message = "Report contains no submissions or not-comparable results" if report.exit_code == 2 else "Unexpected parser output differences found"
            raise CommandError(message, returncode=report.exit_code)

    def _rules(self, path: Path | None) -> tuple[ErrorDifferenceRule, ...]:
        if path is None:
            return ()
        try:
            return load_error_rules(json.loads(Path(path).read_text(encoding="utf-8")))
        except (OSError, UnicodeError, ValueError, TypeError):
            raise CommandError("Unable to load the reviewed error policy; check its JSON schema and TANF Section 1 scope.", returncode=2) from None
