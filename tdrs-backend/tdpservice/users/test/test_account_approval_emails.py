"""Module for testing the automated account emails."""

from django.core import mail

import pytest

from tdpservice.users.models import User


@pytest.mark.django_db
@pytest.mark.parametrize(
    "account_approval_status,expected_subject",
    [
        ("Access request", "Access Request Submitted"),
        ("Approved", "Access Request Approved"),
        ("Denied", "Access Request Denied"),
        ("Deactivated", "Account is Deactivated"),
    ],
)
def test_account_approval_status_sends_email(
    user, account_approval_status, expected_subject
):
    """Test that an email is sent when account_approval_status changes."""
    user = User.objects.get(username=user.username)
    user.account_approval_status = account_approval_status
    user.save()

    assert user.account_approval_status == account_approval_status
    assert len(mail.outbox) == 1
    assert mail.outbox[0].subject == expected_subject
