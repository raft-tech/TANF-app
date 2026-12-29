"""Test user utils."""

import time
from unittest.mock import Mock

from django.core.exceptions import SuspiciousOperation

import pytest
from rest_framework import status

from ..api import utils


@pytest.mark.django_db
def test_get_nonce_and_state(client):
    """Test method for getting the nonce and state."""
    state = "teststate2"
    nonce = "testnonce2"
    session = client.session
    session["state_nonce_tracker"] = {
        "nonce": nonce,
        "state": state,
        "added_on": time.time(),
    }
    session.save()
    sessionvals = utils.get_nonce_and_state(session)
    assert sessionvals["state"] == state
    assert sessionvals["nonce"] == nonce


@pytest.mark.django_db
@pytest.mark.parametrize(
    "tracker",
    [
        {"nonce": "testnonce2", "added_on": time.time()},
        {"state": "teststate2", "added_on": time.time()},
        None,
    ],
)
def test_get_nonce_and_state_raises_when_missing_session_data(client, tracker):
    """Raise SuspiciousOperation when tracker, state, or nonce is missing from session."""
    session = client.session
    if tracker is not None:
        session["state_nonce_tracker"] = tracker
    session.save()
    with pytest.raises(SuspiciousOperation):
        utils.get_nonce_and_state(session)


@pytest.mark.django_db
def test_response_redirect_redirects():
    """Response redirect redirects."""
    id_token = "dummy"
    user = Mock()
    user.groups.filter.return_value.exists.return_value = False
    response = utils.response_redirect(user, id_token)
    assert response.status_code == status.HTTP_302_FOUND
