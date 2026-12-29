"""Test signals."""
import logging
from unittest.mock import call

from django.contrib.auth.models import Group

import pytest

from tdpservice.users.test.factories import AdminUserFactory, UserFactory

logger = logging.getLogger(__name__)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "action,expected_event",
    [
        ("add", "added"),
        ("remove", "removed"),
        ("clear", "removed"),
    ],
)
def test_user_group_changed_triggers_email_if_ofa_system_admin(
    mocker, action, expected_event
):
    """Signal emails System Owner only when OFA System Admin group is added/removed/cleared."""
    mock_email = mocker.patch(
        "tdpservice.users.signals.email_system_owner_system_admin_role_change"
    )
    group_ofa_admin = Group.objects.get(name="OFA System Admin")
    group_data_analyst = Group.objects.get(name="Data Analyst")

    instance = UserFactory.create()

    if action == "add":
        instance.groups.add(group_data_analyst)
        assert not mock_email.called
        instance.groups.add(group_ofa_admin)
    elif action == "remove":
        instance.groups.add(group_data_analyst)
        instance.groups.remove(group_data_analyst)
        assert not mock_email.called
        instance.groups.add(group_ofa_admin)
        instance.groups.remove(group_ofa_admin)
    else:
        instance.groups.add(group_data_analyst)
        instance.groups.clear()
        assert not mock_email.called
        instance.groups.add(group_ofa_admin)
        instance.groups.clear()

    mock_email.assert_has_calls([call(instance, expected_event)])


@pytest.mark.django_db
@pytest.mark.parametrize(
    "field,initial,target,expected_event",
    [
        ("is_staff", False, True, "is_staff_assigned"),
        ("is_superuser", False, True, "is_superuser_assigned"),
        ("is_staff", True, False, "is_staff_removed"),
        ("is_superuser", True, False, "is_superuser_removed"),
    ],
)
def test_user_is_staff_superuser_changed_triggers_email(
    mocker, field, initial, target, expected_event
):
    """Signal emails System Owner when is_staff or is_superuser is assigned or removed."""
    mock_email = mocker.patch(
        "tdpservice.users.signals.email_system_owner_system_admin_role_change"
    )
    instance = UserFactory.create()
    if initial:
        setattr(instance, field, initial)
        instance.save()

    setattr(instance, field, target)
    instance.save()

    mock_email.assert_has_calls([call(instance, expected_event)])


@pytest.mark.django_db
def test_user_is_staff_superuser_created(mocker):
    """Test user_is_staff_superuser_created signal.

    Signal sends an email to System Owner on creating a user with System Admin permissions.
    """
    mock_email = mocker.patch(
        "tdpservice.users.signals.email_system_owner_system_admin_role_change"
    )
    instance = AdminUserFactory.create()

    mock_email.assert_has_calls(
        [
            call(instance, "is_staff_assigned"),
            call(instance, "is_superuser_assigned"),
        ]
    )
