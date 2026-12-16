"""Test cases for feedback report email helper."""

from datetime import date

import pytest
from unittest.mock import patch, MagicMock
from django.core import mail
from django.utils import timezone

from tdpservice.email.helpers.feedback_report import send_feedback_report_available_email


@pytest.fixture
def mock_report_file(stt, user):
    """Create a mock ReportFile for testing."""
    report_file = MagicMock()
    report_file.id = 1
    report_file.stt = stt
    report_file.year = 2025
    report_file.date_extracted_on = date(2025, 1, 31)
    report_file.created_at = timezone.now()
    report_file.user = user
    report_file.notes = ""
    return report_file


@pytest.mark.django_db
class TestSendFeedbackReportAvailableEmail:
    """Tests for send_feedback_report_available_email function."""

    def test_sends_email_to_recipients(self, mock_report_file):
        """Test that email is sent to provided recipients."""
        recipients = ["user1@example.com", "user2@example.com"]

        send_feedback_report_available_email(mock_report_file, recipients)

        assert len(mail.outbox) == 1
        assert mock_report_file.stt.name in mail.outbox[0].subject
        assert "2025" in mail.outbox[0].subject

    def test_does_not_send_email_when_no_recipients(self, mock_report_file):
        """Test that no email is sent when recipients list is empty."""
        send_feedback_report_available_email(mock_report_file, [])

        assert len(mail.outbox) == 0

    def test_does_not_send_email_when_recipients_is_none(self, mock_report_file):
        """Test that no email is sent when recipients is None."""
        send_feedback_report_available_email(mock_report_file, None)

        assert len(mail.outbox) == 0

    def test_email_contains_expected_text_message(self, mock_report_file):
        """Test that email body contains expected text."""
        recipients = ["user@example.com"]

        send_feedback_report_available_email(mock_report_file, recipients)

        assert len(mail.outbox) == 1
        assert mock_report_file.stt.name in mail.outbox[0].body
        assert "2025" in mail.outbox[0].body
        assert "01/31/2025" in mail.outbox[0].body

    def test_uses_correct_email_template(self, mock_report_file):
        """Test that the correct email template is referenced."""
        recipients = ["user@example.com"]

        with patch("tdpservice.email.helpers.feedback_report.automated_email") as mock_email:
            send_feedback_report_available_email(mock_report_file, recipients)

            mock_email.assert_called_once()
            call_kwargs = mock_email.call_args[1]
            assert call_kwargs["email_path"] == "feedback/report-available.html"

    def test_email_context_contains_required_fields(self, mock_report_file):
        """Test that email context contains all required template variables."""
        recipients = ["user@example.com"]

        with patch("tdpservice.email.helpers.feedback_report.automated_email") as mock_email:
            send_feedback_report_available_email(mock_report_file, recipients)

            call_kwargs = mock_email.call_args[1]
            context = call_kwargs["email_context"]

            assert "stt_name" in context
            assert "fiscal_year" in context
            assert "date_extracted_on" in context
            assert "report_date" in context
            assert "url" in context
            assert "subject" in context

            assert context["stt_name"] == mock_report_file.stt.name
            assert context["fiscal_year"] == 2025
            assert context["date_extracted_on"] == "01/31/2025"

    def test_handles_report_file_without_user(self, stt):
        """Test that email is sent even if report_file.user is None."""
        report_file = MagicMock()
        report_file.id = 1
        report_file.stt = stt
        report_file.year = 2025
        report_file.date_extracted_on = date(2025, 1, 31)
        report_file.created_at = timezone.now()
        report_file.user = None

        recipients = ["user@example.com"]

        send_feedback_report_available_email(report_file, recipients)

        assert len(mail.outbox) == 1

    def test_handles_report_file_without_date_extracted_on(self, stt, user):
        """Test that email is sent even if date_extracted_on is None."""
        report_file = MagicMock()
        report_file.id = 1
        report_file.stt = stt
        report_file.year = 2025
        report_file.date_extracted_on = None
        report_file.created_at = timezone.now()
        report_file.user = user

        recipients = ["user@example.com"]

        send_feedback_report_available_email(report_file, recipients)

        assert len(mail.outbox) == 1
        assert "N/A" in mail.outbox[0].body

    @pytest.mark.parametrize(
        "report_type,expected_label",
        [
            ("TANF_SSP", "TANF/SSP"),
            ("FRA", "FRA"),
            ("TRIBAL_TANF", "Tribal TANF"),
            ("TANF", "TANF/SSP"),
            (None, "TANF/SSP"),
        ],
    )
    def test_report_type_uses_expected_label_in_subject_body_and_context(
        self, mock_report_file, mocker, report_type, expected_label
    ):
        """Report type maps to the expected label in email subject, body, and context."""
        mock_report_file.report_type = report_type
        recipients = ["user@example.com"]

        send_feedback_report_available_email(mock_report_file, recipients)

        assert len(mail.outbox) == 1
        assert f"{expected_label} Feedback Report Available" in mail.outbox[0].subject
        assert f"{expected_label} feedback report" in mail.outbox[0].body

        mock_email = mocker.patch(
            "tdpservice.email.helpers.feedback_report.automated_email"
        )
        send_feedback_report_available_email(mock_report_file, recipients)

        context = mock_email.call_args[1]["email_context"]
        assert context["report_type"] == report_type
        assert context["report_type_label"] == expected_label

    def test_email_with_notes_includes_notes_in_context_and_text_message(
        self, mock_report_file
    ):
        """Test that notes are included in email context and body when present."""
        mock_report_file.notes = "Special notes regarding recalculation."
        recipients = ["user@example.com"]

        with patch(
            "tdpservice.email.helpers.feedback_report.automated_email"
        ) as mock_email:
            send_feedback_report_available_email(mock_report_file, recipients)

            call_kwargs = mock_email.call_args[1]
            assert call_kwargs["email_context"]["notes"] == "Special notes regarding recalculation."
            assert "Notes:\nSpecial notes regarding recalculation." in call_kwargs["text_message"]

    def test_email_without_notes_omits_notes_from_text_message(
        self, mock_report_file
    ):
        """Test that notes section is omitted from text message when empty."""
        mock_report_file.notes = ""
        recipients = ["user@example.com"]

        with patch(
            "tdpservice.email.helpers.feedback_report.automated_email"
        ) as mock_email:
            send_feedback_report_available_email(mock_report_file, recipients)

            call_kwargs = mock_email.call_args[1]
            assert call_kwargs["email_context"]["notes"] == ""
            assert "Notes:\n" not in call_kwargs["text_message"]

    def test_email_reads_notes_from_source(self, mock_report_file):
        """Test that notes derived from source are included in email context and body."""
        mock_source = MagicMock()
        mock_source.notes = "Source-level notes for report."
        mock_report_file.source = mock_source
        mock_report_file.notes = mock_source.notes
        recipients = ["user@example.com"]

        with patch(
            "tdpservice.email.helpers.feedback_report.automated_email"
        ) as mock_email:
            send_feedback_report_available_email(mock_report_file, recipients)

            call_kwargs = mock_email.call_args[1]
            assert call_kwargs["email_context"]["notes"] == "Source-level notes for report."
            assert "Notes:\nSource-level notes for report." in call_kwargs["text_message"]
