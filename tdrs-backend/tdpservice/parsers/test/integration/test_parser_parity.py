"""Compare persisted outputs from real Python and isolated Go-shadow parsing."""

import json
import time
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from typing import Callable, Iterator
from uuid import uuid4

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.db.models.fields.files import FieldFile

import pytest
from celery import current_app

from tdpservice.data_files.enums import GoParserMode, SubmissionState
from tdpservice.data_files.models import DataFile, ShadowDataFile
from tdpservice.data_files.submission_lifecycle import complete_datafile_av_scan, start_datafile_av_scan
from tdpservice.parsers.models import DataFileSummary, ShadowDataFileSummary, ShadowParserError
from tdpservice.parsers.parity import ReportSelection
from tdpservice.parsers.parity_snapshots import generate_report
from tdpservice.parsers.test.factories import ParsingFileFactory
from tdpservice.scheduling import parser_task
from tdpservice.search_indexes.models.shadow import ShadowTANF_T1

pytestmark = [pytest.mark.go_parser_integration, pytest.mark.django_db(transaction=True)]
DATA = Path(__file__).resolve().parents[1] / "data"
EMPTY = b"HEADER20244A06   TAN1ED\nTRAILER0000000         "
FINAL_STATES = {SubmissionState.PARSE_COMPLETED, SubmissionState.PARSED_WITH_ERRORS, SubmissionState.PARSE_FAILED}


def _delete_owned_object(field: FieldFile) -> None:
    storage = field.storage
    key = storage._normalize_name(field.name)
    # Ordinary storage.delete only adds a delete marker in a versioned bucket.
    for version in storage.bucket.object_versions.filter(Prefix=key):
        if version.object_key == key:
            version.delete()
    assert not storage.exists(field.name)


@pytest.fixture
def paired_parse(mocker, request) -> Iterator[Callable[..., DataFile]]:
    """Use the real routing path without sending Python work to a shared queue."""
    assert connection.settings_dict["NAME"].startswith("tdrs_go_integration_")
    assert settings.USE_LOCALSTACK
    assert settings.CELERY_GO_PARSER_QUEUE.startswith("go-parser-integration-")
    mocker.patch.object(parser_task, "GO_PARSER_QUEUE", settings.CELERY_GO_PARSER_QUEUE)
    mocker.patch.object(parser_task.parse, "delay", side_effect=parser_task.parse.run)
    mocker.patch.object(parser_task.logger.handlers[2], "doRollover")
    mocker.patch.object(parser_task, "send_data_submitted_email")
    send_task = current_app.send_task

    def isolated_send(name: str, **kwargs):
        assert name == parser_task.GO_PARSER_TASK_NAME
        assert kwargs["queue"] == settings.CELERY_GO_PARSER_QUEUE
        return send_task(name, **kwargs)

    dispatch = mocker.patch.object(current_app, "send_task", side_effect=isolated_send)
    created = []

    def run(data: bytes | DataFile = EMPTY, *, year: int = 2025, quarter: str = "Q1") -> DataFile:
        filename = f"parity-{uuid4().hex}.txt"
        file = data if isinstance(data, DataFile) else ParsingFileFactory(
            parser_mode=GoParserMode.GO_SHADOW, year=year, quarter=quarter,
            original_filename=filename, file__filename=filename, file__data=data,
        )
        file.parser_mode = GoParserMode.GO_SHADOW
        file.save(update_fields=["parser_mode"])
        created.append(file)
        event = uuid4()
        start_datafile_av_scan(file, event_id=event)
        complete_datafile_av_scan(file, "clean", event_id=event)
        request.node.parser_workers_unsettled = True
        parser_task.queue_parse(file.pk, event_id=event)
        assert dispatch.call_count == len(created)
        assert dispatch.call_args.kwargs["queue"] == settings.CELERY_GO_PARSER_QUEUE
        shadow = ShadowDataFile.objects.get(pk=file.pk)
        # queue_parse deliberately ignores Celery results; wait for persisted finalization.
        deadline = time.monotonic() + 360
        while time.monotonic() < deadline:
            shadow.refresh_from_db()
            if shadow.state in FINAL_STATES:
                break
            time.sleep(0.1)
        else:
            pytest.fail(f"Shadow finalization timed out for file {file.pk}; isolated task must stop workers")
        request.node.parser_workers_unsettled = False
        file.refresh_from_db()
        assert file.state in FINAL_STATES - {SubmissionState.PARSE_FAILED}
        assert shadow.state in FINAL_STATES - {SubmissionState.PARSE_FAILED}
        assert file.current_parse_token is None
        assert DataFileSummary.objects.get(datafile=file).status != DataFileSummary.Status.PENDING
        assert ShadowDataFileSummary.objects.get(datafile=shadow).status != DataFileSummary.Status.PENDING
        return file

    try:
        yield run
    finally:
        if not getattr(request.node, "parser_workers_unsettled", False):
            for file in created:
                for model in (DataFileSummary, ShadowDataFileSummary):
                    summary = model.objects.filter(datafile_id=file.pk).first()
                    if summary and summary.error_report:
                        _delete_owned_object(summary.error_report)
                _delete_owned_object(file.file)


def _report(file: DataFile, *, detail_limit: int = 100) -> dict:
    report = generate_report(ReportSelection(file_ids=(file.pk,)), detail_limit=detail_limit)
    value = report.as_dict()["files"][0]
    assert value["outcome"] != "not_comparable", value
    return value


def test_parser_parity_empty_accepted_submission(paired_parse) -> None:
    """Verify a completed zero-record submission is a real match, not absent output."""
    file = paired_parse()
    value = _report(file)
    assert value["outcome"] == "exact_parity", value
    assert value["record_counts"]["total"] == {"python": 0, "go": 0}
    assert DataFileSummary.objects.get(datafile=file).status == DataFileSummary.Status.ACCEPTED


@pytest.mark.parametrize("filename,counts,errors,findings,status", [
    ("small_tanf_section1.txt", (5, 5, 6), (5, 5), {"error_metadata": 5, "summary_field": 1},
     DataFileSummary.Status.ACCEPTED_WITH_ERRORS),
    ("tanf_section1_blanks.txt", (1, 1, 1), (23, 23), {"go_only_error": 23, "python_only_error": 23},
     DataFileSummary.Status.ACCEPTED_WITH_ERRORS),
    ("small_correct_file.txt", (0, 0, 0), (2, 3), {"error_metadata": 1, "go_only_error": 2, "python_only_error": 1},
     DataFileSummary.Status.REJECTED),
])
def test_parser_parity_small_corpus(
    paired_parse, filename: str, counts: tuple[int, ...], errors: tuple[int, int], findings: dict, status: str,
) -> None:
    """Detect observed strict discrepancies without approving parser behavior."""
    file = paired_parse((DATA / filename).read_bytes(), year=2021)
    value = _report(file)
    assert value["outcome"] == "differences"
    assert value["difference_counts"] == findings
    assert value["accepted_rule_counts"] == {}
    assert value["record_counts"] == {
        **{model: {"python": count, "go": count} for model, count in zip(("T1", "T2", "T3"), counts)},
        "total": {"python": sum(counts), "go": sum(counts)},
    }
    assert tuple(value["error_counts"][side]["active"] for side in ("python", "go")) == errors
    assert DataFileSummary.objects.get(datafile=file).status == status
    assert ShadowDataFileSummary.objects.get(datafile_id=file.pk).status == status
    if filename == "small_tanf_section1.txt":
        assert DataFileSummary.objects.get(datafile=file).total_number_of_records_in_file == 16
        assert ShadowDataFileSummary.objects.get(datafile_id=file.pk).total_number_of_records_in_file == 15
        metadata = [item for item in value["differences"] if item["kind"] == "error_metadata"]
        assert [(item["category"], item["line_number"]) for item in metadata] == [
            ("3", 3), ("3", 9), ("3", 12), ("2", 15), ("3", 15),
        ]


def test_parser_parity_injected_discrepancies(paired_parse) -> None:
    """Detect post-completion record multiplicity and error changes independently."""
    file = paired_parse()
    assert _report(file)["outcome"] == "exact_parity"
    ShadowTANF_T1.objects.create(datafile_id=file.pk, line_number=2)
    ShadowTANF_T1.objects.create(datafile_id=file.pk, line_number=2)
    ShadowParserError.objects.create(file_id=file.pk, row_number=2, error_type="3",
                                     field_name="SSN", error_message="Synthetic injected error")
    value = _report(file)
    assert value["outcome"] == "differences"
    assert value["difference_counts"] == {"record_count": 1, "go_only_record": 2, "go_only_error": 1}
    assert value["record_counts"]["T1"] == {"python": 0, "go": 2}
    limited = _report(file, detail_limit=0)
    assert limited["difference_counts"] == value["difference_counts"]
    assert limited["details_truncated"]
    assert limited["differences"] == []


def test_parser_parity_submission_window(paired_parse) -> None:
    """Account for completed and unusable submissions without listing their IDs."""
    first, second, unusable, outside = [paired_parse() for _ in range(4)]
    start, end = datetime(2026, 11, 1, tzinfo=timezone.utc), datetime(2026, 12, 1, tzinfo=timezone.utc)
    DataFile.objects.filter(pk__in=[first.pk, second.pk, unusable.pk]).update(created_at=start)
    DataFile.objects.filter(pk=outside.pk).update(created_at=end)
    ShadowDataFile.objects.filter(pk=unusable.pk).update(state=SubmissionState.PARSE_STARTED)
    selection = ReportSelection(start, end, "UTC")
    report = generate_report(selection).as_dict()
    assert {item["file_id"] for item in report["files"]} == {first.pk, second.pk, unusable.pk}
    assert report["totals"]["selected"] == 3
    assert report["totals"]["compared"] == report["totals"]["exact_parity"] == 2
    assert report["totals"]["not_comparable"] == 1
    assert report["exit_code"] == 2
    for format in ("text", "json"):
        output = StringIO()
        with pytest.raises(CommandError) as error:
            call_command("compare_parser_outputs", submitted_from="2026-11-01", submitted_before="2026-12-01",
                         format=format, stdout=output)
        assert error.value.returncode == 2
        if format == "json":
            assert json.loads(output.getvalue()) == report
        else:
            assert json.dumps(report["selection"], sort_keys=True) in output.getvalue()
            assert json.dumps(report["totals"], sort_keys=True) in output.getvalue()


@pytest.mark.parametrize("fixture,children,errors,findings", [
    ("one_child_t3_file", (1, 1), (0, 0), {}),
    ("t3_file_two_child", (1, 2), (1, 0),
     {"go_only_record": 1, "python_only_error": 1, "record_count": 1, "summary_field": 3}),
    ("tanf_s1_exact_dup_file", (0, 0), (4, 6),
     {"error_metadata": 1, "go_only_error": 5, "python_only_error": 3}),
])
def test_parser_parity_segments_and_duplicates(
    paired_parse, request, fixture: str, children: tuple[int, int], errors: tuple[int, int], findings: dict,
) -> None:
    """Exercise absent/short second children and duplicate handling through both parsers."""
    file = paired_parse(request.getfixturevalue(fixture))
    value = _report(file)
    assert value["difference_counts"] == findings
    assert value["record_counts"]["T3"] == dict(zip(("python", "go"), children))
    assert tuple(value["error_counts"][side]["active"] for side in ("python", "go")) == errors
    assert value["outcome"] == ("differences" if findings else "exact_parity")
    if fixture == "t3_file_two_child":
        assert [(item["category"], item["line_number"]) for item in value["differences"]
                if item["section"] == "errors"] == [("7", 3)]
        assert {item["fields"][0] for item in value["differences"] if item["section"] == "summary"} == {
            "case_aggregates", "status", "total_number_of_records_created",
        }
    if fixture == "tanf_s1_exact_dup_file":
        assert value["record_counts"]["total"] == {"python": 0, "go": 0}


@pytest.mark.parametrize("filename,year,quarter", [
    ("ADS.E2J.FTP1.TS06", 2022, "Q1"),
    ("ADS.E2J.NDM1.TS53_fake.rollback.txt", 2023, "Q2"),
])
def test_parser_parity_corpus(paired_parse, filename: str, year: int, quarter: str) -> None:
    """Exercise full-file extraction and rollback with bounded retained diagnostics."""
    file = paired_parse((DATA / filename).read_bytes(), year=year, quarter=quarter)
    value = _report(file, detail_limit=3)
    assert value["outcome"] == "differences"
    assert value["accepted_rule_counts"] == {}
    if filename == "ADS.E2J.FTP1.TS06":
        counts = {"T1": 815, "T2": 882, "T3": 1376, "total": 3073}
        assert value["record_counts"] == {model: {"python": count, "go": count} for model, count in counts.items()}
        assert value["difference_counts"] == {
            "error_metadata": 1477, "go_only_error": 678, "python_only_error": 678, "summary_field": 1,
        }
        assert tuple(value["error_counts"][side]["active"] for side in ("python", "go")) == (2155, 2155)
        assert value["details_truncated"]
        assert len(value["differences"]) == 3
        assert DataFileSummary.objects.get(datafile=file).total_number_of_records_in_file == 3073
        assert ShadowDataFileSummary.objects.get(datafile_id=file.pk).total_number_of_records_in_file == 2643
    else:
        assert all(counts == {"python": 0, "go": 0} for counts in value["record_counts"].values())
        assert value["difference_counts"] == {"error_metadata": 1, "summary_field": 2}
        assert tuple(value["error_counts"][side]["active"] for side in ("python", "go")) == (1, 1)
        assert value["differences"][-1]["category"] == "1"
        assert value["differences"][-1]["line_number"] == 13609
        assert DataFileSummary.objects.get(datafile=file).status == DataFileSummary.Status.REJECTED
        assert ShadowDataFileSummary.objects.get(datafile_id=file.pk).status == DataFileSummary.Status.REJECTED
