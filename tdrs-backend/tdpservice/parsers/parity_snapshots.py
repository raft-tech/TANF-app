"""Read completed Python/Go-shadow pairs inside a PostgreSQL read-only snapshot."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Iterator, Sequence
from uuid import UUID

from django.db import connection, models, transaction

from tdpservice.data_files.enums import GoParserMode, SubmissionState
from tdpservice.data_files.models import (
    DataFile, DataFileStateTransition, Program, ReparseFileMeta, Section, ShadowDataFile,
)
from tdpservice.parsers.models import (
    DataFileSummary, ParserError, ShadowDataFileSummary, ShadowParserError,
)
from tdpservice.parsers.parity import (
    ERROR_FIELDS, IDENTITY_FIELDS, STORAGE_FIELDS, SUMMARY_FIELDS,
    BatchReport, ErrorDifferenceRule, FileComparison, Outcome, ParsedRecord,
    ParserErrorSnapshot, ParserSnapshot, ParseTiming, RecordSet, ReportSelection,
    compare_file,
)
from tdpservice.search_indexes.models.shadow import ShadowTANF_T1, ShadowTANF_T2, ShadowTANF_T3
from tdpservice.search_indexes.models.tanf import TANF_T1, TANF_T2, TANF_T3

RECORD_MODELS = {
    "python": {"T1": TANF_T1, "T2": TANF_T2, "T3": TANF_T3},
    "go": {"T1": ShadowTANF_T1, "T2": ShadowTANF_T2, "T3": ShadowTANF_T3},
}
SUCCESS_STATES = (SubmissionState.PARSE_COMPLETED, SubmissionState.PARSED_WITH_ERRORS)
PARSE_EVENTS = (
    *SUCCESS_STATES, SubmissionState.PARSE_STARTED, SubmissionState.PARSE_FAILED,
    SubmissionState.REPARSE_REQUESTED, SubmissionState.STUCK, SubmissionState.CANCELED,
)
FILE_FIELDS = (
    "id", "created_at", "state", "section__program__code", "section__name",
    *(name for name in IDENTITY_FIELDS if name not in {"program_code", "section_name"}),
)
CHUNK_SIZE = 200


@dataclass(frozen=True)
class _Attempt:
    event_id: UUID
    reparse_meta_id: int | None
    timing: ParseTiming


@contextmanager
def read_only_snapshot() -> Iterator[None]:
    """Fail closed rather than downgrade to a writable or inconsistent connection."""
    if connection.vendor != "postgresql":
        raise ValueError("Parser parity requires a PostgreSQL read-only snapshot")
    if connection.in_atomic_block or not connection.get_autocommit():
        raise ValueError("Run parser parity outside an existing database transaction")
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield


def generate_report(
    selection: ReportSelection,
    *,
    rules: Sequence[ErrorDifferenceRule] = (),
    detail_limit: int = 100,
) -> BatchReport:
    """Compare only selected submissions; unusable pairs remain in the report."""
    if type(detail_limit) is not int or detail_limit < 0:
        raise ValueError("The detail limit must be a nonnegative integer")
    with read_only_snapshot():
        results = tuple(
            _compare_pair(file_id, rules, detail_limit)
            for file_id in _selected_ids(selection)
        )
    return BatchReport(selection, results)


def _selected_ids(selection: ReportSelection) -> Iterator[int]:
    if selection.file_ids:
        yield from sorted(set(selection.file_ids))
        return
    candidates = DataFile.objects.filter(
        section__program__code=Program.Code.TANF,
        section__name=Section.Name.ACTIVE_CASE_DATA,
        is_program_audit=False,
        created_at__gte=selection.submitted_from,
        created_at__lt=selection.submitted_before,
    ).order_by("created_at", "pk")
    yield from candidates.values_list("pk", flat=True).iterator(chunk_size=CHUNK_SIZE)


def _file_row(model: type[models.Model], file_id: int) -> dict[str, Any] | None:
    fields = FILE_FIELDS
    if model is DataFile:
        fields = (*fields, "parser_mode", "current_parse_token")
    return model.objects.filter(pk=file_id).values(*fields).first()


def _identity(row: dict[str, Any]) -> dict[str, Any]:
    values = {name: row[name] for name in IDENTITY_FIELDS if name not in {"program_code", "section_name"}}
    values.update(program_code=row["section__program__code"], section_name=row["section__name"])
    # Foreign-key UUIDs are identities, not parsed domain values or JSON numbers.
    return {name: str(value) if isinstance(value, UUID) else value for name, value in values.items()}


def _empty_records(label: str) -> dict[str, RecordSet]:
    return {
        name: RecordSet(tuple(field.name for field in model._meta.concrete_fields if field.name not in STORAGE_FIELDS))
        for name, model in RECORD_MODELS[label].items()
    }


def _header_snapshot(row: dict[str, Any], label: str, summary: dict | None) -> ParserSnapshot:
    return ParserSnapshot(
        identity=_identity(row), summary=summary, records=_empty_records(label),
        ready=True, submitted_at=row["created_at"],
    )


def _blocked(file_id: int, submitted_at: datetime | None, reasons: set[str]) -> FileComparison:
    return FileComparison(
        file_id=file_id, outcome=Outcome.NOT_COMPARABLE, reasons=tuple(sorted(reasons)),
        record_counts={}, error_counts={}, difference_counts={}, accepted_rule_counts={},
        differences=(), submitted_at=submitted_at,
    )


def _compare_pair(file_id: int, rules: Sequence[ErrorDifferenceRule], detail_limit: int) -> FileComparison:
    python = _file_row(DataFile, file_id)
    if python is None:
        return _blocked(file_id, None, {"python_output_missing"})
    reasons = _production_reasons(python)
    if reasons:
        return _blocked(file_id, python["created_at"], reasons)
    go = _file_row(ShadowDataFile, file_id)
    if go is None:
        return _blocked(file_id, python["created_at"], {"go_output_missing"})
    summaries = [
        model.objects.filter(datafile_id=file_id).values(*SUMMARY_FIELDS).first()
        for model in (DataFileSummary, ShadowDataFileSummary)
    ]
    snapshots = [_header_snapshot(row, label, summary)
                 for row, label, summary in zip((python, go), ("python", "go"), summaries)]
    # Identity and summary availability can be checked without reading record payloads.
    preflight = compare_file(file_id, *snapshots, rules=rules, detail_limit=detail_limit)
    if preflight.outcome == Outcome.NOT_COMPARABLE:
        return preflight
    attempts = []
    for row, model, label, summary in zip(
        (python, go), (DataFile, ShadowDataFile), ("python", "go"), summaries,
    ):
        attempt, failures = _completed_attempt(row, model, label, summary)
        attempts.append(attempt)
        reasons.update(failures)
    if not reasons and (attempts[0].event_id, attempts[0].reparse_meta_id) != (
        attempts[1].event_id, attempts[1].reparse_meta_id,
    ):
        reasons.add("parse_attempt_mismatch")
    if reasons:
        return _blocked(file_id, python["created_at"], reasons)
    return compare_file(
        file_id,
        _load_snapshot(python, "python", summaries[0], attempts[0]),
        _load_snapshot(go, "go", summaries[1], attempts[1]),
        rules=rules, detail_limit=detail_limit,
    )


def _production_reasons(row: dict[str, Any]) -> set[str]:
    reasons = set()
    if (row["section__program__code"], row["section__name"], row["is_program_audit"]) != (
        Program.Code.TANF, Section.Name.ACTIVE_CASE_DATA, False,
    ):
        reasons.add("unsupported_scope")
    if row["parser_mode"] != GoParserMode.GO_SHADOW:
        reasons.add("not_go_shadow_route")
    if row["current_parse_token"] is not None:
        reasons.add("active_parse_owner")
    if not row["file"]:
        reasons.add("source_object_missing")
    if row["state"] not in (*SUCCESS_STATES, SubmissionState.COMPLETED):
        reasons.add("python_parse_not_completed")
    if ReparseFileMeta.objects.filter(data_file_id=row["id"], finished=False).exists():
        reasons.add("active_reparse")
    return reasons


def _completed_attempt(
    row: dict[str, Any], model: type[models.Model], label: str, summary: dict,
) -> tuple[_Attempt | None, set[str]]:
    history = DataFileStateTransition.objects.filter(
        content_type__app_label=model._meta.app_label,
        content_type__model=model._meta.model_name,
        object_id=str(row["id"]), event_type=DataFileStateTransition.EVENT_TYPE,
        next_state__in=PARSE_EVENTS,
    ).order_by("-created_at", "-pk")
    fields = ("event_id", "reparse_meta_id", "source", "next_state", "created_at", "pk", "task_name")
    latest = history.values(*fields).first()
    start = history.filter(next_state=SubmissionState.PARSE_STARTED).values(*fields).first()
    reasons = _attempt_reasons(row, label, summary, latest, start)
    if reasons:
        return None, reasons
    return _Attempt(latest["event_id"], latest["reparse_meta_id"],
                    ParseTiming(start["created_at"], latest["created_at"])), set()


def _attempt_reasons(row: dict, label: str, summary: dict, latest: dict | None, start: dict | None) -> set[str]:
    if latest is None or start is None:
        return {f"{label}_parse_history_missing"}
    expected = SubmissionState.PARSE_COMPLETED if summary["status"] == DataFileSummary.Status.ACCEPTED else SubmissionState.PARSED_WITH_ERRORS
    if latest["next_state"] not in SUCCESS_STATES:
        return {f"{label}_latest_parse_not_completed"}
    if row["state"] not in ((expected, SubmissionState.COMPLETED) if label == "python" else (expected,)):
        return {f"{label}_state_summary_mismatch"}
    if latest["next_state"] != expected:
        return {f"{label}_history_summary_mismatch"}
    source = "python_parser" if label == "python" else "go_parser"
    if latest["source"] != source or start["source"] != source:
        return {f"{label}_parser_provenance_missing"}
    if label == "go" and latest["task_name"] != "tdpservice.scheduling.parser_task.post_parse":
        return {"go_finalization_missing"}
    if (start["event_id"], start["reparse_meta_id"]) != (latest["event_id"], latest["reparse_meta_id"]):
        return {f"{label}_start_finish_mismatch"}
    return set()


def _load_snapshot(row: dict, label: str, summary: dict, attempt: _Attempt) -> ParserSnapshot:
    records = {name: _load_records(model, row["id"]) for name, model in RECORD_MODELS[label].items()}
    error_model = ParserError if label == "python" else ShadowParserError
    error_rows = error_model.objects.filter(file_id=row["id"]).values(
        *ERROR_FIELDS, "file_id", "deprecated", "object_id",
        "content_type__app_label", "content_type__model",
    ).order_by("pk").iterator(chunk_size=CHUNK_SIZE)
    errors = tuple(ParserErrorSnapshot(
        file_id=item["file_id"], values={name: item[name] for name in ERROR_FIELDS},
        content_type=(f"{item['content_type__app_label']}.{item['content_type__model']}"
                      if item["content_type__app_label"] is not None else None),
        object_id=item["object_id"], deprecated=item["deprecated"],
    ) for item in error_rows)
    return ParserSnapshot(
        identity=_identity(row), summary=summary, records=records, errors=errors,
        ready=True, submitted_at=row["created_at"], timing=attempt.timing,
    )


def _load_records(model: type[models.Model], file_id: int) -> RecordSet:
    names = tuple(field.name for field in model._meta.concrete_fields if field.name not in STORAGE_FIELDS)
    rows = model.objects.filter(datafile_id=file_id).values(
        "id", "datafile_id", "line_number", *names,
    ).order_by("line_number", "pk").iterator(chunk_size=CHUNK_SIZE)
    return RecordSet(names, tuple(ParsedRecord(
        item["id"], item["datafile_id"], item["line_number"], {name: item[name] for name in names},
    ) for item in rows))
