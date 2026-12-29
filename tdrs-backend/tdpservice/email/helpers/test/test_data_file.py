"""Test functions for data_file email helper."""

from datetime import datetime, timezone

from django.core import mail

import pytest

from tdpservice.data_files.models import DataFile, Program, Section
from tdpservice.email.helpers.data_file import (
    get_pia_quarter_label,
    get_tanf_aggregates_context_count,
    get_tanf_total_errors_context_count,
    send_data_submitted_email,
    send_stuck_file_email,
)
from tdpservice.parsers.models import DataFileSummary


@pytest.mark.django_db
def test_send_data_submitted_email_no_email_for_pending(user, stt):
    """Test that send_data_submitted_email sends nothing for PENDING datafiles."""
    df = DataFile(
        user=user,
        section=Section.objects.get(
            program__code=Program.Code.TANF,
            name=Section.Name.ACTIVE_CASE_DATA,
        ),
        quarter="Q1",
        year=2021,
        stt=stt,
    )

    dfs = DataFileSummary(
        datafile=df,
        status=DataFileSummary.Status.PENDING,
    )

    recipients = ["test@not-real.com"]

    send_data_submitted_email(dfs, recipients)

    assert len(mail.outbox) == 0


@pytest.mark.django_db
@pytest.mark.parametrize(
    "section,status,subject,friendly_program_type,program_type,is_reprocessed",
    [
        # tribal
        (
            Section.Name.CLOSED_CASE_DATA,
            DataFileSummary.Status.ACCEPTED,
            f"Tribal {Section.Name.CLOSED_CASE_DATA} Successfully Submitted Without Errors",
            "Tribal TANF",
            Program.Code.TRIBAL,
            False,
        ),
        (
            Section.Name.CLOSED_CASE_DATA,
            DataFileSummary.Status.ACCEPTED,
            f"Tribal {Section.Name.CLOSED_CASE_DATA} Submission Errors Resolved",
            "Tribal TANF",
            Program.Code.TRIBAL,
            True,
        ),
        (
            Section.Name.ACTIVE_CASE_DATA,
            DataFileSummary.Status.ACCEPTED,
            f"Tribal {Section.Name.ACTIVE_CASE_DATA} Successfully Submitted Without Errors",
            "Tribal TANF",
            Program.Code.TRIBAL,
            False,
        ),
        (
            Section.Name.ACTIVE_CASE_DATA,
            DataFileSummary.Status.ACCEPTED,
            f"Tribal {Section.Name.ACTIVE_CASE_DATA} Submission Errors Resolved",
            "Tribal TANF",
            Program.Code.TRIBAL,
            True,
        ),
        (
            Section.Name.AGGREGATE_DATA,
            DataFileSummary.Status.ACCEPTED_WITH_ERRORS,
            f"Action Required: Tribal {Section.Name.AGGREGATE_DATA} Contains Errors",
            "Tribal TANF",
            Program.Code.TRIBAL,
            False,
        ),
        (
            Section.Name.AGGREGATE_DATA,
            DataFileSummary.Status.ACCEPTED_WITH_ERRORS,
            f"Action Required: Error Report Available for Tribal {Section.Name.AGGREGATE_DATA} Submission",
            "Tribal TANF",
            Program.Code.TRIBAL,
            True,
        ),
        (
            Section.Name.STRATUM_DATA,
            DataFileSummary.Status.PARTIALLY_ACCEPTED,
            f"Action Required: Tribal {Section.Name.STRATUM_DATA} Contains Errors",
            "Tribal TANF",
            Program.Code.TRIBAL,
            False,
        ),
        (
            Section.Name.STRATUM_DATA,
            DataFileSummary.Status.PARTIALLY_ACCEPTED,
            f"Action Required: Error Report Available for Tribal {Section.Name.STRATUM_DATA} Submission",
            "Tribal TANF",
            Program.Code.TRIBAL,
            True,
        ),
        (
            Section.Name.STRATUM_DATA,
            DataFileSummary.Status.REJECTED,
            f"Action Required: Tribal {Section.Name.STRATUM_DATA} Contains Errors",
            "Tribal TANF",
            Program.Code.TRIBAL,
            False,
        ),
        (
            Section.Name.STRATUM_DATA,
            DataFileSummary.Status.REJECTED,
            f"Action Required: Error Report Available for Tribal {Section.Name.STRATUM_DATA} Submission",
            "Tribal TANF",
            Program.Code.TRIBAL,
            True,
        ),
        # ssp
        (
            Section.Name.AGGREGATE_DATA,
            DataFileSummary.Status.ACCEPTED,
            f"SSP {Section.Name.AGGREGATE_DATA} Successfully Submitted Without Errors",
            "SSP",
            Program.Code.SSP,
            False,
        ),
        (
            Section.Name.AGGREGATE_DATA,
            DataFileSummary.Status.ACCEPTED,
            f"SSP {Section.Name.AGGREGATE_DATA} Submission Errors Resolved",
            "SSP",
            Program.Code.SSP,
            True,
        ),
        (
            Section.Name.CLOSED_CASE_DATA,
            DataFileSummary.Status.ACCEPTED,
            f"SSP {Section.Name.CLOSED_CASE_DATA} Successfully Submitted Without Errors",
            "SSP",
            Program.Code.SSP,
            False,
        ),
        (
            Section.Name.CLOSED_CASE_DATA,
            DataFileSummary.Status.ACCEPTED,
            f"SSP {Section.Name.CLOSED_CASE_DATA} Submission Errors Resolved",
            "SSP",
            Program.Code.SSP,
            True,
        ),
        (
            Section.Name.ACTIVE_CASE_DATA,
            DataFileSummary.Status.ACCEPTED_WITH_ERRORS,
            f"Action Required: SSP {Section.Name.ACTIVE_CASE_DATA} Contains Errors",
            "SSP",
            Program.Code.SSP,
            False,
        ),
        (
            Section.Name.ACTIVE_CASE_DATA,
            DataFileSummary.Status.ACCEPTED_WITH_ERRORS,
            f"Action Required: Error Report Available for SSP {Section.Name.ACTIVE_CASE_DATA} Submission",
            "SSP",
            Program.Code.SSP,
            True,
        ),
        (
            Section.Name.STRATUM_DATA,
            DataFileSummary.Status.PARTIALLY_ACCEPTED,
            f"Action Required: SSP {Section.Name.STRATUM_DATA} Contains Errors",
            "SSP",
            Program.Code.SSP,
            False,
        ),
        (
            Section.Name.STRATUM_DATA,
            DataFileSummary.Status.PARTIALLY_ACCEPTED,
            f"Action Required: Error Report Available for SSP {Section.Name.STRATUM_DATA} Submission",
            "SSP",
            Program.Code.SSP,
            True,
        ),
        (
            Section.Name.STRATUM_DATA,
            DataFileSummary.Status.REJECTED,
            f"Action Required: SSP {Section.Name.STRATUM_DATA} Contains Errors",
            "SSP",
            Program.Code.SSP,
            False,
        ),
        (
            Section.Name.STRATUM_DATA,
            DataFileSummary.Status.REJECTED,
            f"Action Required: Error Report Available for SSP {Section.Name.STRATUM_DATA} Submission",
            "SSP",
            Program.Code.SSP,
            True,
        ),
        # tanf
        (
            Section.Name.ACTIVE_CASE_DATA,
            DataFileSummary.Status.ACCEPTED,
            f"{Section.Name.ACTIVE_CASE_DATA} Successfully Submitted Without Errors",
            "TANF",
            Program.Code.TANF,
            False,
        ),
        (
            Section.Name.ACTIVE_CASE_DATA,
            DataFileSummary.Status.ACCEPTED,
            f"{Section.Name.ACTIVE_CASE_DATA} Submission Errors Resolved",
            "TANF",
            Program.Code.TANF,
            True,
        ),
        (
            Section.Name.CLOSED_CASE_DATA,
            DataFileSummary.Status.ACCEPTED,
            f"{Section.Name.CLOSED_CASE_DATA} Successfully Submitted Without Errors",
            "TANF",
            Program.Code.TANF,
            False,
        ),
        (
            Section.Name.CLOSED_CASE_DATA,
            DataFileSummary.Status.ACCEPTED,
            f"{Section.Name.CLOSED_CASE_DATA} Submission Errors Resolved",
            "TANF",
            Program.Code.TANF,
            True,
        ),
        (
            Section.Name.AGGREGATE_DATA,
            DataFileSummary.Status.ACCEPTED_WITH_ERRORS,
            f"Action Required: {Section.Name.AGGREGATE_DATA} Contains Errors",
            "TANF",
            Program.Code.TANF,
            False,
        ),
        (
            Section.Name.AGGREGATE_DATA,
            DataFileSummary.Status.ACCEPTED_WITH_ERRORS,
            f"Action Required: Error Report Available for {Section.Name.AGGREGATE_DATA} Submission",
            "TANF",
            Program.Code.TANF,
            True,
        ),
        (
            Section.Name.STRATUM_DATA,
            DataFileSummary.Status.PARTIALLY_ACCEPTED,
            f"Action Required: {Section.Name.STRATUM_DATA} Contains Errors",
            "TANF",
            Program.Code.TANF,
            False,
        ),
        (
            Section.Name.STRATUM_DATA,
            DataFileSummary.Status.PARTIALLY_ACCEPTED,
            f"Action Required: Error Report Available for {Section.Name.STRATUM_DATA} Submission",
            "TANF",
            Program.Code.TANF,
            True,
        ),
        (
            Section.Name.STRATUM_DATA,
            DataFileSummary.Status.REJECTED,
            f"Action Required: {Section.Name.STRATUM_DATA} Contains Errors",
            "TANF",
            Program.Code.TANF,
            False,
        ),
        (
            Section.Name.STRATUM_DATA,
            DataFileSummary.Status.REJECTED,
            f"Action Required: Error Report Available for {Section.Name.STRATUM_DATA} Submission",
            "TANF",
            Program.Code.TANF,
            True,
        ),
        # fra
        (
            Section.Name.FRA_WORK_OUTCOMES,
            DataFileSummary.Status.ACCEPTED,
            f"{Section.Name.FRA_WORK_OUTCOMES} Successfully Submitted Without Errors",
            "FRA",
            Program.Code.FRA,
            False,
        ),
        (
            Section.Name.FRA_WORK_OUTCOMES,
            DataFileSummary.Status.ACCEPTED,
            f"{Section.Name.FRA_WORK_OUTCOMES} Submission Errors Resolved",
            "FRA",
            Program.Code.FRA,
            True,
        ),
        (
            Section.Name.FRA_WORK_OUTCOMES,
            DataFileSummary.Status.REJECTED,
            f"Action Required: {Section.Name.FRA_WORK_OUTCOMES} Contains Errors",
            "FRA",
            Program.Code.FRA,
            False,
        ),
        (
            Section.Name.FRA_WORK_OUTCOMES,
            DataFileSummary.Status.REJECTED,
            f"Action Required: Error Report Available for {Section.Name.FRA_WORK_OUTCOMES} Submission",
            "FRA",
            Program.Code.FRA,
            True,
        ),
    ],
)
def test_send_data_submitted_email(
    user,
    stt,
    section,
    status,
    subject,
    friendly_program_type,
    program_type,
    is_reprocessed,
):
    """Test that the send_data_submitted_email function runs."""
    df = DataFile(
        user=user,
        section=Section.objects.get(program__code=program_type, name=section),
        quarter="Q1",
        year=2021,
        stt=stt,
    )

    dfs = DataFileSummary(
        datafile=df,
        status=status,
    )

    recipients = ["test@not-real.com"]

    send_data_submitted_email(dfs, recipients, is_reprocessed)

    has_errors = status != DataFileSummary.Status.ACCEPTED
    has_errors_msg = (
        f"{friendly_program_type} has been submitted and processed with errors."
    )
    no_errors_msg = (
        f"{friendly_program_type} has been submitted and processed without errors."
    )
    msg = has_errors_msg if has_errors else no_errors_msg

    assert len(mail.outbox) == 1
    assert mail.outbox[0].subject == subject
    assert mail.outbox[0].body == msg


_PIA_Q1_LABEL = "Quarter 1 (October - December)"
_PIA_FILE_TYPE = "TANF Program Integrity Audit"


@pytest.mark.django_db
@pytest.mark.parametrize(
    "status,expected_subject,expected_text,is_reprocessed",
    [
        (
            DataFileSummary.Status.ACCEPTED,
            f"{_PIA_FILE_TYPE}: {_PIA_Q1_LABEL} Successfully Submitted Without Errors",
            f"{_PIA_FILE_TYPE} has been submitted and processed without errors.",
            False,
        ),
        (
            DataFileSummary.Status.ACCEPTED,
            f"{_PIA_FILE_TYPE}: {_PIA_Q1_LABEL} Submission Errors Resolved",
            f"{_PIA_FILE_TYPE} has been submitted and processed without errors.",
            True,
        ),
        (
            DataFileSummary.Status.ACCEPTED_WITH_ERRORS,
            f"Action Required: {_PIA_FILE_TYPE}: {_PIA_Q1_LABEL} Contains Errors",
            f"{_PIA_FILE_TYPE} has been submitted and processed with errors.",
            False,
        ),
        (
            DataFileSummary.Status.ACCEPTED_WITH_ERRORS,
            f"Action Required: Error Report Available for {_PIA_FILE_TYPE}: {_PIA_Q1_LABEL} Submission",
            f"{_PIA_FILE_TYPE} has been submitted and processed with errors.",
            True,
        ),
        (
            DataFileSummary.Status.PARTIALLY_ACCEPTED,
            f"Action Required: {_PIA_FILE_TYPE}: {_PIA_Q1_LABEL} Contains Errors",
            f"{_PIA_FILE_TYPE} has been submitted and processed with errors.",
            False,
        ),
        (
            DataFileSummary.Status.PARTIALLY_ACCEPTED,
            f"Action Required: Error Report Available for {_PIA_FILE_TYPE}: {_PIA_Q1_LABEL} Submission",
            f"{_PIA_FILE_TYPE} has been submitted and processed with errors.",
            True,
        ),
        (
            DataFileSummary.Status.REJECTED,
            f"Action Required: {_PIA_FILE_TYPE}: {_PIA_Q1_LABEL} Contains Errors",
            f"{_PIA_FILE_TYPE} has been submitted and processed with errors.",
            False,
        ),
        (
            DataFileSummary.Status.REJECTED,
            f"Action Required: Error Report Available for {_PIA_FILE_TYPE}: {_PIA_Q1_LABEL} Submission",
            f"{_PIA_FILE_TYPE} has been submitted and processed with errors.",
            True,
        ),
    ],
)
def test_send_data_submitted_email_pia(
    user, stt, status, expected_subject, expected_text, is_reprocessed
):
    """Test that PIA submissions use distinct subjects, text, and quarter-based templates."""
    df = DataFile(
        user=user,
        section=Section.objects.get(
            program__code=Program.Code.TANF,
            name=Section.Name.ACTIVE_CASE_DATA,
        ),
        quarter=DataFile.Quarter.Q1,
        year=2021,
        stt=stt,
        is_program_audit=True,
    )

    dfs = DataFileSummary(datafile=df, status=status)

    send_data_submitted_email(dfs, ["test@not-real.com"], is_reprocessed)

    assert len(mail.outbox) == 1
    assert mail.outbox[0].subject == expected_subject
    assert mail.outbox[0].body == expected_text


class TestGetPiaQuarterLabel:
    """Tests for get_pia_quarter_label."""

    @pytest.mark.parametrize(
        "quarter,expected",
        [
            (DataFile.Quarter.Q1, "Quarter 1 (October - December)"),
            (DataFile.Quarter.Q2, "Quarter 2 (January - March)"),
            (DataFile.Quarter.Q3, "Quarter 3 (April - June)"),
            (DataFile.Quarter.Q4, "Quarter 4 (July - September)"),
        ],
    )
    def test_quarter_labels(self, quarter, expected):
        """Test that all quarters map to correct human-readable labels."""
        assert get_pia_quarter_label(quarter) == expected


class TestGetTanfAggregatesContextCount:
    """Tests for get_tanf_aggregates_context_count."""

    @pytest.mark.parametrize(
        "case_aggregates,expected",
        [
            (
                {
                    "months": [
                        {
                            "month": "Jan",
                            "accepted_without_errors": 10,
                            "accepted_with_errors": 2,
                        },
                        {
                            "month": "Feb",
                            "accepted_without_errors": 8,
                            "accepted_with_errors": 3,
                        },
                        {
                            "month": "Mar",
                            "accepted_without_errors": 12,
                            "accepted_with_errors": 1,
                        },
                    ],
                    "rejected": 5,
                },
                {
                    "cases_without_errors": 30,
                    "cases_with_errors": 6,
                    "records_unable_to_process": 5,
                },
            ),
            (
                {
                    "months": [
                        {
                            "month": "Jan",
                            "accepted_without_errors": "N/A",
                            "accepted_with_errors": "N/A",
                        },
                    ],
                    "rejected": 0,
                },
                {
                    "cases_without_errors": 0,
                    "cases_with_errors": 0,
                    "records_unable_to_process": 0,
                },
            ),
            (
                None,
                {
                    "cases_without_errors": 0,
                    "cases_with_errors": 0,
                    "records_unable_to_process": 0,
                },
            ),
        ],
    )
    def test_aggregates_context_count(self, case_aggregates, expected):
        """Aggregate case counts across months, N/A values, and empty aggregates."""
        dfs = DataFileSummary()
        dfs.case_aggregates = case_aggregates
        assert get_tanf_aggregates_context_count(dfs) == expected


class TestGetTanfTotalErrorsContextCount:
    """Tests for get_tanf_total_errors_context_count."""

    @pytest.mark.parametrize(
        "case_aggregates,expected",
        [
            (
                {
                    "months": [
                        {"month": "Jan", "total_errors": 5},
                        {"month": "Feb", "total_errors": 3},
                        {"month": "Mar", "total_errors": 7},
                    ],
                },
                {"total_errors": 15},
            ),
            (
                {
                    "months": [
                        {"month": "Jan", "total_errors": "N/A"},
                        {"month": "Feb", "total_errors": "N/A"},
                    ],
                },
                {"total_errors": 0},
            ),
            (None, {"total_errors": 0}),
            (
                {
                    "months": [
                        {"month": "Jan", "total_errors": 5},
                        {"month": "Feb", "total_errors": "N/A"},
                        {"month": "Mar", "total_errors": 10},
                    ],
                },
                {"total_errors": 15},
            ),
        ],
    )
    def test_total_errors_context_count(self, case_aggregates, expected):
        """Sum total_errors across months, N/A values, mixed values, and empty aggregates."""
        dfs = DataFileSummary()
        dfs.case_aggregates = case_aggregates
        assert get_tanf_total_errors_context_count(dfs) == expected


@pytest.mark.django_db
def test_send_stuck_file_email(user, stt):
    """Test that the send_stuck_file_email function runs."""

    df1 = DataFile(
        user=user,
        section=Section.objects.get(
            program__code=Program.Code.TANF,
            name=Section.Name.ACTIVE_CASE_DATA,
        ),
        quarter="Q1",
        year=2025,
        stt=stt,
    )
    df2 = DataFile(
        user=user,
        section=Section.objects.get(
            program__code=Program.Code.TANF,
            name=Section.Name.CLOSED_CASE_DATA,
        ),
        quarter="Q1",
        year=2025,
        stt=stt,
    )
    stuck_files = [df1, df2]

    recipients = ["test@not-real.com"]

    send_stuck_file_email(stuck_files, recipients)

    assert len(mail.outbox) == 1
    assert mail.outbox[0].subject == "List of submitted files in stuck state"
    assert mail.outbox[0].body == "The system has detected stuck files."


@pytest.mark.django_db
@pytest.mark.parametrize(
    "stt_timezone,expected_timestamp",
    [
        ("America/Chicago", "01/15/2024 12:00 PM CST"),
        ("America/New_York", "01/15/2024 01:00 PM EST"),
        ("", "01/15/2024 06:00 PM UTC"),
    ],
)
def test_submission_date_formatted_in_stt_timezone(
    user, stt, stt_timezone, expected_timestamp
):
    """Format email submission_date in the STT timezone or fall back to UTC."""
    stt.timezone = stt_timezone
    stt.save()

    df = DataFile.objects.create(
        user=user,
        section=Section.objects.get(
            program__code=Program.Code.TANF,
            name=Section.Name.ACTIVE_CASE_DATA,
        ),
        quarter="Q1",
        year=2021,
        version=1,
        stt=stt,
    )
    DataFile.objects.filter(pk=df.pk).update(
        created_at=datetime(2024, 1, 15, 18, 0, 0, tzinfo=timezone.utc)
    )
    df.refresh_from_db()

    dfs = DataFileSummary.objects.create(
        datafile=df,
        status=DataFileSummary.Status.ACCEPTED,
    )

    send_data_submitted_email(dfs, ["test@not-real.com"])

    assert len(mail.outbox) == 1
    body = mail.outbox[0].alternatives[0][0]  # HTML body
    assert expected_timestamp in body
