"""Database and CLI behavior for read-only submission-window parity reports."""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from typing import Callable
from uuid import uuid4

from django.contrib.contenttypes.models import ContentType
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection, transaction
from django.test import override_settings
from django.test.utils import CaptureQueriesContext

import pytest

from tdpservice.core.models import BaseLog
from tdpservice.data_files.enums import GoParserMode, SubmissionState
from tdpservice.data_files.models import (
    DataFile, DataFileStateTransition, Program, ReparseFileMeta, Section,
    ShadowDataFile, create_or_update_shadow_data_file,
)
from tdpservice.data_files.test.factories import DataFileFactory
from tdpservice.parsers.models import (
    DataFileSummary, ParserError, ShadowDataFileSummary, ShadowParserError,
)
from tdpservice.parsers.parity import ReportSelection
from tdpservice.parsers.parity_snapshots import RECORD_MODELS, generate_report, read_only_snapshot
from tdpservice.parsers.test.factories import ReparseMetaFactory

pytestmark = pytest.mark.django_db(transaction=True)
START = datetime(2026, 11, 1, tzinfo=timezone.utc)
END = datetime(2026, 12, 1, tzinfo=timezone.utc)
WINDOW_ARGS = ("--submitted-from", "2026-11-01", "--submitted-before", "2026-12-01")
SENSITIVE = "sensitive-synthetic-sentinel"


def _transition(file, state: str, event_id, source: str, reparse_meta_id: int | None = None):
    return DataFileStateTransition.objects.create_for_object(
        file, previous_state=SubmissionState.PARSE_STARTED, next_state=state,
        event_id=event_id, source=source, reparse_meta_id=reparse_meta_id,
        task_name="tdpservice.scheduling.parser_task.post_parse" if source == "go_parser" else None,
    )


@pytest.fixture
def make_pair() -> Callable[..., SimpleNamespace]:
    """Create committed synthetic outputs without parsing, S3 uploads, or workers."""
    def create(*, submitted_at=START, status=DataFileSummary.Status.ACCEPTED, **options):
        state = SubmissionState.PARSE_COMPLETED if status == DataFileSummary.Status.ACCEPTED else SubmissionState.PARSED_WITH_ERRORS
        file = DataFileFactory(**{
            "file": "parity/synthetic.txt", "parser_mode": GoParserMode.GO_SHADOW,
            "state": state, "s3_versioning_id": "synthetic-v1", **options,
        })
        DataFile.objects.filter(pk=file.pk).update(created_at=submitted_at)
        file.refresh_from_db()
        shadow = create_or_update_shadow_data_file(file)
        summary_values = {
            "status": status, "case_aggregates": {},
            "total_number_of_records_in_file": 3, "total_number_of_records_created": 3,
        }
        summaries = (
            DataFileSummary.objects.create(datafile=file, **summary_values),
            ShadowDataFileSummary.objects.create(datafile=shadow, **summary_values),
        )
        event_id = uuid4()
        histories, records = {}, {}
        for label, parent, source in (("python", file, "python_parser"), ("go", shadow, "go_parser")):
            histories[label] = (
                _transition(parent, SubmissionState.PARSE_STARTED, event_id, source),
                _transition(parent, state, event_id, source),
            )
            records[label] = {}
            for line, (name, model) in enumerate(RECORD_MODELS[label].items(), start=2):
                values = {"SSN": "000000001"} if name in ("T2", "T3") else {}
                records[label][name] = model.objects.create(
                    datafile=parent, RecordType=name, RPT_MONTH_YEAR=202610,
                    CASE_NUMBER="00000000001", line_number=line, **values,
                )
        return SimpleNamespace(file=file, shadow=shadow, summaries=summaries, event_id=event_id,
                               histories=histories, records=records)
    return create


def _run(*arguments: str, **options) -> SimpleNamespace:
    stdout, stderr = StringIO(), StringIO()
    code, message = 0, ""
    try:
        call_command("compare_parser_outputs", *arguments, stdout=stdout, stderr=stderr, **options)
    except CommandError as error:
        code, message = error.returncode, str(error)
    output = stdout.getvalue()
    return SimpleNamespace(code=code, output=output, stderr=stderr.getvalue(), message=message,
                           data=json.loads(output) if output.lstrip().startswith("{") else None)


def _id_report(file_id: int, *arguments: str) -> SimpleNamespace:
    return _run("--datafile-id", str(file_id), "--format", "json", *arguments)


def _error_pair(pair, *, deprecated: bool = False, message: str = "Synthetic invalid SSN") -> None:
    for label, parent, model in (("python", pair.file, ParserError), ("go", pair.shadow, ShadowParserError)):
        record = pair.records[label]["T2"]
        model.objects.create(
            file=parent, row_number=3, error_type="3", field_name="SSN", error_message=message,
            fields_json=["SSN"], values_json={"SSN": "000000001"}, deprecated=deprecated,
            content_type=ContentType.objects.get_for_model(type(record)), object_id=record.pk,
        )


def test_completed_pair_compares_all_three_models_and_uuid_identities(make_pair) -> None:
    """Read full typed payloads and normalize only independent storage identities."""
    pair = make_pair()
    result = _id_report(pair.file.pk)
    assert result.code == 0
    value = result.data["files"][0]
    assert value["outcome"] == "exact_parity"
    assert value["record_counts"] == {name: {"python": 1, "go": 1} for name in ("T1", "T2", "T3")} | {
        "total": {"python": 3, "go": 3},
    }
    assert value["timing"]["python"]["elapsed_seconds"] >= 0
    assert value["timing"]["go"]["measurement"] == "lifecycle_wall_clock_including_finalization"


@pytest.mark.parametrize("side", ["python", "go"])
def test_wrong_table_error_references_fail_the_command(make_pair, side: str) -> None:
    """Do not match errors whose content type points into the other parser's tables."""
    pair = make_pair()
    _error_pair(pair)
    assert _id_report(pair.file.pk).code == 0
    other_side = "go" if side == "python" else "python"
    error_model = ParserError if side == "python" else ShadowParserError
    parent = pair.file if side == "python" else pair.shadow
    wrong_type = ContentType.objects.get_for_model(type(pair.records[other_side]["T2"]))
    error_model.objects.filter(file=parent).update(content_type=wrong_type)

    result = _id_report(pair.file.pk)

    assert result.code == 1
    value = result.data["files"][0]
    assert value["outcome"] == "differences"
    assert value["difference_counts"]["error_record_table"] == 1
    assert value["error_counts"][side]["unresolved_references"] == 1
    assert "content_type" in result.output


@pytest.mark.parametrize("status", [
    DataFileSummary.Status.ACCEPTED_WITH_ERRORS, DataFileSummary.Status.PARTIALLY_ACCEPTED,
    DataFileSummary.Status.REJECTED,
])
def test_successful_validation_rejections_and_error_outcomes_remain_comparable(make_pair, status: str) -> None:
    """A rejected summary does not imply a technically failed parser attempt."""
    pair = make_pair(status=status)
    _error_pair(pair)
    _error_pair(pair, deprecated=True)
    result = _id_report(pair.file.pk)
    assert result.code == 0
    assert result.data["files"][0]["error_counts"]["python"]["deprecated"] == 1
    assert result.data["files"][0]["error_counts"]["go"]["active"] == 1


def test_upload_window_is_start_inclusive_end_exclusive_and_keeps_all_versions(make_pair) -> None:
    """Filter by upload timestamp rather than reporting period or newest version."""
    before = make_pair(submitted_at=START - timedelta(microseconds=1))
    first = make_pair(submitted_at=START)
    newer = make_pair(submitted_at=START + timedelta(days=1), stt=first.file.stt, user=first.file.user, version=2)
    last = make_pair(submitted_at=END - timedelta(microseconds=1), year=2020, quarter="Q3")
    after = make_pair(submitted_at=END)
    result = _run(*WINDOW_ARGS, "--format", "json")
    assert result.code == 0
    assert [value["file_id"] for value in result.data["files"]] == [first.file.pk, newer.file.pk, last.file.pk]
    assert result.data["totals"]["selected"] == result.data["totals"]["compared"] == 3
    assert before.file.pk not in [value["file_id"] for value in result.data["files"]]
    assert after.file.pk not in [value["file_id"] for value in result.data["files"]]


def test_date_range_excludes_other_scopes_but_counts_every_route(make_pair) -> None:
    """Missing and non-shadow routes cannot disappear from selected totals."""
    good = make_pair()
    wrong_routes = [make_pair(parser_mode=mode) for mode in (None, GoParserMode.PYTHON_ONLY, GoParserMode.GO_ONLY)]
    for options in ({"program_type": Program.Code.SSP}, {"section": Section.Name.CLOSED_CASE_DATA}, {"is_program_audit": True}):
        make_pair(**options)
    result = _run(*WINDOW_ARGS, "--format", "json")
    assert result.code == 2
    assert result.data["totals"]["selected"] == 4
    assert result.data["totals"]["compared"] == 1
    assert result.data["totals"]["not_comparable_reasons"] == {"not_go_shadow_route": 3}
    assert {value["file_id"] for value in result.data["files"]} == {good.file.pk, *(pair.file.pk for pair in wrong_routes)}


def test_excluded_or_unready_pairs_do_not_load_record_or_error_payloads(make_pair, mocker) -> None:
    """Apply selection and readiness predicates before retrieving sensitive rows."""
    make_pair(submitted_at=END)
    make_pair(parser_mode=GoParserMode.PYTHON_ONLY)
    loader = mocker.patch("tdpservice.parsers.parity_snapshots._load_snapshot", side_effect=AssertionError("Unexpected payload read"))
    result = _run(*WINDOW_ARGS, "--format", "json")
    assert result.code == 2
    assert result.data["totals"]["selected"] == 1
    loader.assert_not_called()


def test_empty_date_range_reports_no_submissions_not_parity() -> None:
    """An empty selection is an explicit non-success with zero comparisons."""
    result = _run(*WINDOW_ARGS, "--format", "json")
    assert result.code == 2
    assert result.data["outcome"] == "no_submissions"
    assert result.data["totals"]["selected"] == result.data["totals"]["compared"] == 0


@pytest.mark.parametrize("arguments", [
    (), ("--submitted-from", "2026-11-01"), ("--submitted-before", "2026-12-01"),
    ("--submitted-from", "2026-11-01", "--submitted-before", "2026-11-01"),
    ("--submitted-from", "2026-12-01", "--submitted-before", "2026-11-01"),
    ("--submitted-from", "2026-1-1", "--submitted-before", "2026-12-01"),
    ("--submitted-from", "2026-02-30", "--submitted-before", "2026-12-01"),
    ("--submitted-from", "not-a-date", "--submitted-before", "2026-12-01"),
    (*WINDOW_ARGS, "--datafile-id", "1"), ("--datafile-id", "0"),
    (*WINDOW_ARGS, "--max-differences", "-1"),
])
def test_invalid_arguments_fail_before_any_database_read(arguments: tuple, django_assert_num_queries) -> None:
    """Never silently expand a malformed selector into an all-time report."""
    with django_assert_num_queries(0):
        result = _run(*arguments)
    assert result.code == 2
    assert result.output == ""


@override_settings(TIME_ZONE="America/New_York")
def test_date_boundaries_use_configured_timezone_across_dst(make_pair) -> None:
    """Resolve each midnight independently rather than assuming a 24-hour day."""
    before = make_pair(submitted_at=datetime(2026, 3, 8, 4, 59, 59, tzinfo=timezone.utc))
    included = make_pair(submitted_at=datetime(2026, 3, 8, 5, tzinfo=timezone.utc))
    end = make_pair(submitted_at=datetime(2026, 3, 9, 4, tzinfo=timezone.utc))
    result = _run("--submitted-from", "2026-03-08", "--submitted-before", "2026-03-09", "--format", "json")
    assert result.code == 0
    assert [value["file_id"] for value in result.data["files"]] == [included.file.pk]
    assert result.data["selection"]["submitted_from"] == "2026-03-08T00:00:00-05:00"
    assert result.data["selection"]["submitted_before"] == "2026-03-09T00:00:00-04:00"
    assert result.data["selection"]["timezone"] == "America/New_York"
    assert before.file.pk != end.file.pk


@override_settings(TIME_ZONE="Pacific/Apia")
def test_nonexistent_local_midnight_is_rejected_without_queries(django_assert_num_queries) -> None:
    """A timezone's skipped calendar day cannot silently alter the requested window."""
    with django_assert_num_queries(0):
        result = _run("--submitted-from", "2011-12-30", "--submitted-before", "2012-01-01")
    assert result.code == 2
    assert "midnight" in result.message


def test_explicit_ids_deduplicate_and_missing_ids_are_reported(make_pair) -> None:
    """Use explicit IDs as an alternative, not an obligation for batch reports."""
    pair = make_pair()
    result = _run("--datafile-id", str(pair.file.pk), "--datafile-id", str(pair.file.pk),
                  "--datafile-id", "99999999", "--format", "json")
    assert result.code == 2
    assert result.data["totals"]["selected"] == 2
    by_id = {value["file_id"]: value for value in result.data["files"]}
    assert by_id[99999999]["reasons"] == ["python_output_missing"]


@pytest.mark.parametrize("change,reason", [
    ({"current_parse_token": uuid4()}, "active_parse_owner"),
    ({"state": SubmissionState.PARSE_STARTED}, "python_parse_not_completed"),
    ({"state": SubmissionState.PARSE_FAILED}, "python_parse_not_completed"),
    ({"state": SubmissionState.REPARSE_REQUESTED}, "python_parse_not_completed"),
    ({"is_program_audit": True}, "unsupported_scope"),
    ({"file": ""}, "source_object_missing"),
])
def test_production_readiness_failures_are_explicit(make_pair, change: dict, reason: str) -> None:
    """Current ownership and lifecycle failures take precedence over stored rows."""
    pair = make_pair()
    DataFile.objects.filter(pk=pair.file.pk).update(**change)
    result = _id_report(pair.file.pk)
    assert result.code == 2
    assert reason in result.data["files"][0]["reasons"]
    assert result.data["totals"]["compared"] == 0


def test_unfinished_reparse_blocks_comparison_without_changing_upload_selection(make_pair) -> None:
    """Pending reparse metadata is not hidden by an old successful summary."""
    pair = make_pair()
    ReparseFileMeta.objects.create(data_file=pair.file, reparse_meta=ReparseMetaFactory(), finished=False)
    result = _run(*WINDOW_ARGS, "--format", "json")
    assert result.code == 2
    assert result.data["totals"]["selected"] == 1
    assert result.data["files"][0]["reasons"] == ["active_reparse"]


@pytest.mark.parametrize("missing", ["shadow", "python_summary", "go_summary"])
def test_missing_pair_outputs_never_pass_on_zero_records(make_pair, missing: str) -> None:
    """Existing production rows are insufficient evidence of a completed pair."""
    pair = make_pair()
    {"shadow": pair.shadow, "python_summary": pair.summaries[0], "go_summary": pair.summaries[1]}[missing].delete()
    result = _id_report(pair.file.pk)
    assert result.code == 2
    assert result.data["files"][0]["outcome"] == "not_comparable"


@pytest.mark.parametrize("index", [0, 1])
def test_pending_summaries_prevent_payload_reads(make_pair, index: int, mocker) -> None:
    """Neither parser's unfinished finalization can be treated as successful parity."""
    pair = make_pair()
    summary = pair.summaries[index]
    type(summary).objects.filter(pk=summary.pk).update(status=DataFileSummary.Status.PENDING)
    loader = mocker.patch("tdpservice.parsers.parity_snapshots._load_snapshot")
    result = _id_report(pair.file.pk)
    assert result.code == 2
    loader.assert_not_called()


def test_source_version_mismatch_is_redacted_and_prevents_payload_reads(make_pair, mocker) -> None:
    """Do not compare two different source objects even when both look finalized."""
    pair = make_pair()
    ShadowDataFile.objects.filter(pk=pair.shadow.pk).update(s3_versioning_id=SENSITIVE)
    loader = mocker.patch("tdpservice.parsers.parity_snapshots._load_snapshot")
    result = _id_report(pair.file.pk)
    assert result.code == 2
    assert result.data["files"][0]["reasons"] == ["source_identity_mismatch"]
    assert result.data["files"][0]["differences"][0]["fields"] == ["s3_versioning_id"]
    assert SENSITIVE not in result.output
    loader.assert_not_called()


def test_matching_object_ids_do_not_merge_production_and_shadow_histories(make_pair) -> None:
    """The generic content type must distinguish histories with equal file IDs."""
    pair = make_pair()
    for item in pair.histories["go"]:
        item.delete()
    result = _id_report(pair.file.pk)
    assert result.code == 2
    assert result.data["files"][0]["reasons"] == ["go_parse_history_missing"]


def test_different_latest_parse_events_or_reparse_ids_are_not_comparable(make_pair) -> None:
    """Only completed attempts sharing both event and reparse identity may compare."""
    pair = make_pair()
    event_id = uuid4()
    for item in pair.histories["go"]:
        BaseLog.objects.filter(pk=item.pk).update(event_id=event_id)
    result = _id_report(pair.file.pk)
    assert result.code == 2
    assert result.data["files"][0]["reasons"] == ["parse_attempt_mismatch"]
    for item in pair.histories["go"]:
        BaseLog.objects.filter(pk=item.pk).update(event_id=pair.event_id)
        DataFileStateTransition.objects.filter(pk=item.pk).update(reparse_meta_id=55)
    assert _id_report(pair.file.pk).code == 2


@pytest.mark.parametrize("state", [
    SubmissionState.PARSE_STARTED, SubmissionState.PARSE_FAILED,
    SubmissionState.REPARSE_REQUESTED, SubmissionState.STUCK,
])
def test_newer_incomplete_or_failed_parse_history_blocks_old_results(make_pair, state: str) -> None:
    """A stale successful summary cannot hide a later failed or pending attempt."""
    pair = make_pair()
    _transition(pair.shadow, state, uuid4(), "go_parser")
    result = _id_report(pair.file.pk)
    assert result.code == 2
    assert "go_latest_parse_not_completed" in result.data["files"][0]["reasons"]


def test_stale_callback_finishing_after_a_new_start_is_rejected(make_pair) -> None:
    """Latest-start correlation prevents an old shadow callback blessing newer work."""
    pair = make_pair()
    _transition(pair.shadow, SubmissionState.PARSE_STARTED, uuid4(), "go_parser")
    _transition(pair.shadow, SubmissionState.PARSE_COMPLETED, pair.event_id, "go_parser")
    result = _id_report(pair.file.pk)
    assert result.code == 2
    assert result.data["files"][0]["reasons"] == ["go_start_finish_mismatch"]


@pytest.mark.parametrize("change,reason", [
    ({"source": "legacy_state_backfill"}, "go_parser_provenance_missing"),
    ({"task_name": "not_post_parse"}, "go_finalization_missing"),
])
def test_inferred_or_unfinalized_history_is_not_parser_completion(make_pair, change: dict, reason: str) -> None:
    """Only actual parser and post-parse evidence can establish a completed pair."""
    pair = make_pair()
    BaseLog.objects.filter(pk=pair.histories["go"][1].pk).update(**change)
    result = _id_report(pair.file.pk)
    assert result.code == 2
    assert result.data["files"][0]["reasons"] == [reason]


def test_later_non_parse_lifecycle_event_does_not_hide_completed_parse(make_pair) -> None:
    """Later processing completion is not mistaken for a new parse attempt."""
    pair = make_pair()
    DataFile.objects.filter(pk=pair.file.pk).update(state=SubmissionState.COMPLETED)
    _transition(pair.file, SubmissionState.COMPLETED, uuid4(), "etl")
    result = _id_report(pair.file.pk)
    assert result.code == 0


def test_summary_status_must_match_its_own_final_state_and_history(make_pair) -> None:
    """A stale or inconsistent summary cannot be presented as a valid parse result."""
    pair = make_pair()
    ShadowDataFileSummary.objects.filter(pk=pair.summaries[1].pk).update(status=DataFileSummary.Status.REJECTED)
    result = _id_report(pair.file.pk)
    assert result.code == 2
    assert result.data["files"][0]["reasons"] == ["go_state_summary_mismatch"]


def test_different_final_summary_outcomes_are_reported_not_skipped(make_pair) -> None:
    """Each completed parser may legitimately disagree about acceptance status."""
    pair = make_pair()
    ShadowDataFileSummary.objects.filter(pk=pair.summaries[1].pk).update(status=DataFileSummary.Status.REJECTED)
    ShadowDataFile.objects.filter(pk=pair.shadow.pk).update(state=SubmissionState.PARSED_WITH_ERRORS)
    DataFileStateTransition.objects.filter(pk=pair.histories["go"][1].pk).update(next_state=SubmissionState.PARSED_WITH_ERRORS)
    result = _id_report(pair.file.pk)
    assert result.code == 1
    assert result.data["totals"]["compared"] == 1
    assert result.data["files"][0]["difference_counts"] == {"summary_field": 1}


def test_differences_and_unusable_pairs_are_both_reported_in_one_batch(make_pair) -> None:
    """One unusable pair cannot stop or conceal other selected comparisons."""
    changed, unusable = make_pair(), make_pair(parser_mode=GoParserMode.PYTHON_ONLY)
    child = changed.records["go"]["T3"]
    type(child).objects.filter(pk=child.pk).update(SSN="999000999")
    _error_pair(changed)
    ShadowParserError.objects.filter(file=changed.shadow).update(error_message=SENSITIVE)
    result = _run(*WINDOW_ARGS, "--format", "json")
    assert result.code == 2
    assert result.data["totals"]["differences"] == result.data["totals"]["not_comparable"] == 1
    assert {value["file_id"] for value in result.data["files"]} == {changed.file.pk, unusable.file.pk}
    assert SENSITIVE not in result.output
    assert "999000999" not in result.output
    raw = _id_report(changed.file.pk, "--show-values")
    assert raw.code == 1
    assert SENSITIVE in raw.output
    assert "999000999" in raw.output
    assert "WARNING" in raw.stderr


def test_duplicate_children_and_error_multiplicity_survive_database_extraction(make_pair) -> None:
    """The adapter must load every persisted child and active error, not a sample."""
    pair = make_pair()
    child = pair.records["python"]["T3"]
    values = {field.name: getattr(child, field.name) for field in child._meta.concrete_fields
              if field.name not in {"id", "datafile"}}
    type(child).objects.create(datafile=pair.file, **values)
    _error_pair(pair)
    _error_pair(pair)
    ShadowParserError.objects.filter(file=pair.shadow).first().delete()
    result = _id_report(pair.file.pk, "--max-differences", "0")
    assert result.code == 1
    value = result.data["files"][0]
    assert value["record_counts"]["T3"] == {"python": 2, "go": 1}
    assert value["error_counts"]["python"]["active"] == 2
    assert value["error_counts"]["go"]["active"] == 1
    assert value["details_truncated"]
    assert value["differences"] == []


def test_optional_policy_is_explicit_and_cannot_mask_record_mismatches(make_pair, tmp_path) -> None:
    """A reviewed error-only policy never suppresses record or summary findings."""
    pair = make_pair()
    _error_pair(pair)
    ParserError.objects.filter(file=pair.file).update(column_number="1")
    signature = {"error_type": "3", "error_message": "Synthetic invalid SSN", "field_name": "SSN"}
    policy = tmp_path / "synthetic-policy.json"
    policy.write_text(json.dumps([{
        "rule_id": "column_representation", "rationale": "Synthetic test approval", "reference": "synthetic-review",
        "python": {**signature, "column_number": "1"}, "go": {**signature, "column_number": None},
        "max_occurrences": 1, "program": "TAN", "section": 1,
    }]))
    assert _id_report(pair.file.pk).code == 1
    allowed = _id_report(pair.file.pk, "--known-differences", str(policy))
    assert allowed.code == 0
    assert allowed.data["totals"]["accepted_error_differences"] == 1
    record = pair.records["go"]["T1"]
    type(record).objects.filter(pk=record.pk).update(CASH_AMOUNT=9)
    assert _id_report(pair.file.pk, "--known-differences", str(policy)).code == 1


@pytest.mark.parametrize("contents", ["not json", "{}", "[{}]", "[] trailing"])
def test_invalid_policy_fails_safely_before_queries(tmp_path, contents: str, django_assert_num_queries) -> None:
    """Malformed policies must not trigger payload reads or leak their contents."""
    path = tmp_path / "policy.json"
    path.write_text(contents)
    with django_assert_num_queries(0):
        result = _run(*WINDOW_ARGS, "--known-differences", str(path))
    assert result.code == 2
    assert result.output == ""


def test_missing_policy_file_is_a_safe_input_error(tmp_path, django_assert_num_queries) -> None:
    """Do not echo a potentially sensitive filesystem path into failure reports."""
    with django_assert_num_queries(0):
        result = _run(*WINDOW_ARGS, "--known-differences", str(tmp_path / SENSITIVE))
    assert result.code == 2
    assert SENSITIVE not in result.message


def test_text_and_json_agree_on_window_and_outcome_totals(make_pair) -> None:
    """Both formats describe the same bounded submission selection."""
    make_pair()
    text = _run(*WINDOW_ARGS)
    data = _run(*WINDOW_ARGS, "--format", "json").data
    assert text.code == 0
    assert json.dumps(data["selection"], sort_keys=True) in text.output
    assert json.dumps(data["totals"], sort_keys=True) in text.output


def test_transaction_is_repeatable_read_and_database_enforced_read_only(make_pair) -> None:
    """Prevent accidental future ORM writes instead of relying on convention."""
    pair = make_pair()
    with read_only_snapshot():
        with connection.cursor() as cursor:
            cursor.execute("SHOW transaction_read_only")
            assert cursor.fetchone()[0] == "on"
            cursor.execute("SHOW transaction_isolation")
            assert cursor.fetchone()[0] == "repeatable read"
        with pytest.raises(DatabaseError):
            with transaction.atomic():
                DataFile.objects.filter(pk=pair.file.pk).update(slug="should-not-write")
    pair.file.refresh_from_db()
    assert pair.file.slug != "should-not-write"
    with connection.cursor() as cursor:
        cursor.execute("SHOW transaction_read_only")
        assert cursor.fetchone()[0] == "off"


def test_report_queries_do_not_change_data_or_create_missing_content_types(make_pair) -> None:
    """No summary, parsed row, error, history, storage object, or task is created."""
    pair = make_pair()
    _error_pair(pair)
    before = {model: list(model.objects.values().order_by("pk")) for model in (
        DataFile, ShadowDataFile, DataFileSummary, ShadowDataFileSummary,
        ParserError, ShadowParserError, DataFileStateTransition, BaseLog, ContentType,
        *(model for families in RECORD_MODELS.values() for model in families.values()),
    )}
    with CaptureQueriesContext(connection) as queries:
        result = _id_report(pair.file.pk)
    assert result.code == 0
    assert all(not item["sql"].lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")) for item in queries)
    assert before == {model: list(model.objects.values().order_by("pk")) for model in before}


def test_missing_content_type_history_is_not_recreated(make_pair) -> None:
    """Missing correlation evidence must remain missing rather than being seeded."""
    pair = make_pair()
    ContentType.objects.get_for_model(ShadowDataFile).delete()
    before = ContentType.objects.count()
    result = _id_report(pair.file.pk)
    assert result.code == 2
    assert result.data["files"][0]["reasons"] == ["go_parse_history_missing"]
    assert ContentType.objects.count() == before
    assert not ContentType.objects.filter(app_label="data_files", model="shadowdatafile").exists()


def test_nested_transactions_fail_closed() -> None:
    """Do not silently reuse an existing writable or read-committed transaction."""
    with transaction.atomic():
        result = _run(*WINDOW_ARGS)
    assert result.code == 2
    assert result.output == ""


def test_non_postgres_databases_are_not_downgraded_to_writable_reads(mocker) -> None:
    """Unsupported backends must fail rather than silently drop snapshot safety."""
    mocker.patch.object(connection, "vendor", "sqlite")
    result = _run(*WINDOW_ARGS)
    assert result.code == 2
    assert result.output == ""


def test_database_failures_are_redacted(mocker) -> None:
    """SQL parameters or sensitive database exception text must not leak."""
    mocker.patch("tdpservice.parsers.management.commands.compare_parser_outputs.generate_report",
                 side_effect=DatabaseError(SENSITIVE))
    result = _run(*WINDOW_ARGS, "--format", "json")
    assert result.code == 2
    assert result.output == ""
    assert SENSITIVE not in result.message


@pytest.mark.parametrize("expected", [0, 1, 2])
def test_actual_python_command_exit_codes_and_json_stdout(make_pair, expected: int) -> None:
    """Verify process-level behavior without Task's exit remapping or a Docker TTY."""
    pair = make_pair()
    if expected == 1:
        value = pair.records["go"]["T2"]
        type(value).objects.filter(pk=value.pk).update(SSN="000000002")
    if expected == 2:
        ShadowDataFile.objects.filter(pk=pair.shadow.pk).update(state=SubmissionState.PARSE_STARTED)
    env = {**os.environ, "DB_NAME": connection.settings_dict["NAME"]}
    result = subprocess.run(
        [sys.executable, "manage.py", "compare_parser_outputs", "--datafile-id", str(pair.file.pk), "--format", "json"],
        cwd=Path(__file__).resolve().parents[3],
        env=env, capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == expected, result.stderr
    report = json.loads(result.stdout)
    assert report["exit_code"] == expected


def test_public_generator_uses_the_same_guarded_selection(make_pair) -> None:
    """Direct adapter users cannot bypass the read-only snapshot boundary."""
    pair = make_pair()
    report = generate_report(ReportSelection(START, END, "UTC"))
    assert report.exit_code == 0
    assert report.as_dict()["files"][0]["file_id"] == pair.file.pk
