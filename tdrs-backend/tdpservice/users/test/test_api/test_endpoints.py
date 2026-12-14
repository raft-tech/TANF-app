"""Basic User API Endpoint Tests."""

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

import pytest
from rest_framework import status

User = get_user_model()


USERS_URL = "/v1/users/"
ROLES_URL = "/v1/roles/"


@pytest.fixture
def profile_data():
    """Provide generic profile data for access request tests."""
    return {
        "first_name": "Test",
        "last_name": "Test",
        "stt": "",
        "groups": [],
        "is_superuser": False,
        "is_staff": False,
        "last_login": None,
        "access_request": False,
    }


def _authenticate(api_client, request, user_fixture):
    if user_fixture is None:
        return None
    acting_user = request.getfixturevalue(user_fixture)
    api_client.login(username=acting_user.username, password="test_password")
    return acting_user


@pytest.mark.django_db
@pytest.mark.parametrize(
    "user_fixture,expected_status,expected_count",
    [
        (None, status.HTTP_403_FORBIDDEN, None),
        ("user", status.HTTP_403_FORBIDDEN, None),
        ("data_analyst", status.HTTP_200_OK, 1),
        ("ofa_system_admin", status.HTTP_200_OK, 1),
    ],
)
def test_list_users_rbac(
    api_client, request, user_fixture, expected_status, expected_count
):
    """Verify /v1/users/ list permissions and scoping by role."""
    acting_user = _authenticate(api_client, request, user_fixture)
    response = api_client.get(USERS_URL)
    assert response.status_code == expected_status
    if expected_status == status.HTTP_200_OK:
        results = response.data["results"]
        if user_fixture == "data_analyst":
            assert len(results) == expected_count
            assert results[0]["id"] == acting_user.id
        else:
            assert len(results) == User.objects.count()


@pytest.mark.django_db
def test_list_users_admin_sees_all_users(api_client, ofa_system_admin, data_analyst):
    """OFA System Admin sees all users in /v1/users/ list."""
    api_client.login(username=ofa_system_admin.username, password="test_password")
    response = api_client.get(USERS_URL)
    assert response.status_code == status.HTTP_200_OK
    returned_ids = {u["id"] for u in response.data["results"]}
    assert {ofa_system_admin.id, data_analyst.id}.issubset(returned_ids)
    assert len(response.data["results"]) == User.objects.count()


@pytest.mark.django_db
@pytest.mark.parametrize(
    "user_fixture,expected_status",
    [
        (None, status.HTTP_403_FORBIDDEN),
        ("user", status.HTTP_403_FORBIDDEN),
        ("data_analyst", status.HTTP_200_OK),
        ("ofa_system_admin", status.HTTP_200_OK),
    ],
)
def test_get_own_user_rbac(
    api_client, request, data_analyst, user_fixture, expected_status
):
    """Verify /v1/users/<id>/ retrieve permissions for self or unauthenticated."""
    acting_user = _authenticate(api_client, request, user_fixture)
    target = acting_user or data_analyst
    response = api_client.get(f"{USERS_URL}{target.id}/")
    assert response.status_code == expected_status
    if expected_status == status.HTTP_200_OK:
        assert response.data["id"] == target.id
        assert response.data["username"] == target.username


@pytest.mark.django_db
@pytest.mark.parametrize(
    "user_fixture,target_fixture,expected_status",
    [
        ("data_analyst", "ofa_admin", status.HTTP_403_FORBIDDEN),
        ("ofa_system_admin", "data_analyst", status.HTTP_200_OK),
    ],
)
def test_get_other_user_rbac(
    api_client, request, user_fixture, target_fixture, expected_status
):
    """Non-admins cannot retrieve other users; admins can."""
    acting_user = _authenticate(api_client, request, user_fixture)
    target = request.getfixturevalue(target_fixture)
    response = api_client.get(f"{USERS_URL}{target.id}/")
    assert response.status_code == expected_status
    if expected_status == status.HTTP_200_OK:
        assert response.data["id"] == target.id
        assert response.data["id"] != acting_user.id


@pytest.mark.django_db
@pytest.mark.parametrize(
    "user_fixture,expected_status",
    [
        (None, status.HTTP_403_FORBIDDEN),
        ("user", status.HTTP_200_OK),
        ("data_analyst", status.HTTP_200_OK),
    ],
)
def test_request_access_rbac(
    api_client, request, stt, profile_data, user_fixture, expected_status
):
    """Verify /v1/users/request_access/ permissions and profile update."""
    acting_user = _authenticate(api_client, request, user_fixture)
    if user_fixture == "data_analyst":
        profile_data["stt"] = stt.id
    response = api_client.patch(f"{USERS_URL}request_access/", profile_data)
    assert response.status_code == expected_status
    if expected_status == status.HTTP_200_OK:
        assert response.data["id"] == acting_user.id
        assert response.data["first_name"] == "Test"
        assert response.data["last_name"] == "Test"
        assert response.data["account_approval_status"] == "Access request"


@pytest.mark.django_db
def test_request_access_rejects_stt_for_admin_role(
    api_client, ofa_system_admin, stt, profile_data
):
    """Admins cannot be assigned an STT via request_access."""
    api_client.login(username=ofa_system_admin.username, password="test_password")
    profile_data["stt"] = stt.id
    with pytest.raises(ValidationError):
        api_client.patch(f"{USERS_URL}request_access/", profile_data)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "user_fixture,expected_status",
    [
        (None, status.HTTP_403_FORBIDDEN),
        ("user", status.HTTP_403_FORBIDDEN),
        ("data_analyst", status.HTTP_403_FORBIDDEN),
        ("ofa_system_admin", status.HTTP_200_OK),
    ],
)
def test_get_roles_rbac(api_client, request, user_fixture, expected_status):
    """Verify /v1/roles/ list permissions by role."""
    _authenticate(api_client, request, user_fixture)
    response = api_client.get(ROLES_URL)
    assert response.status_code == expected_status
