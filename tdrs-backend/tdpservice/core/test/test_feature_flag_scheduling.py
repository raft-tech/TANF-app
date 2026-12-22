"""Test scheduled feature flag configuration changes."""

from datetime import UTC, datetime, timedelta

from django.core.exceptions import ValidationError

import pytest

from tdpservice.core.feature_flag_scheduling import evaluate_feature_config
from tdpservice.core.models import FeatureFlag


@pytest.mark.parametrize(
    "time_zone,utc_cutoff",
    [
        ("America/Los_Angeles", datetime(2026, 12, 1, 8, tzinfo=UTC)),
        ("Pacific/Guam", datetime(2026, 11, 30, 14, tzinfo=UTC)),
    ],
)
def test_removes_one_year_at_midnight_in_its_configured_zone(
    time_zone: str, utc_cutoff: datetime, mocker
):
    """Keep each zone's last day open through the instant before midnight."""
    config = {
        "activeYears": [2025, 2026],
        "scheduledRemovals": [
            {
                "configKey": "activeYears",
                "values": [2025],
                "localDateTime": "2026-12-01T00:00:00",
                "timeZone": time_zone,
            }
        ],
    }
    now = mocker.patch(
        "tdpservice.core.feature_flag_scheduling.timezone.now",
        return_value=utc_cutoff - timedelta(microseconds=1),
    )
    before_cutoff = evaluate_feature_config(config)
    assert before_cutoff["activeYears"] == [2025, 2026]
    assert (
        before_cutoff["scheduledRemovals"][0]["effectiveAt"] == utc_cutoff.isoformat()
    )

    now.return_value = utc_cutoff
    assert evaluate_feature_config(config)["activeYears"] == [2026]
    assert config["activeYears"] == [2025, 2026]


def test_config_without_scheduled_removals():
    """Keep the existing allowlist when the admin has not set a cutoff."""
    config = {"activeYears": [2025, 2026]}

    assert evaluate_feature_config(config) == config


@pytest.mark.parametrize(
    "local_datetime,time_zone",
    [
        ("2026-12-01T00:00", "Invalid/Zone"),
        ("2026-12-01", "America/New_York"),
        ("2026-03-08T02:30", "America/New_York"),  # Skipped by the spring transition.
        ("2026-11-01T01:30", "America/New_York"),  # Repeated by the fall transition.
    ],
)
def test_flag_rejects_invalid_cutoffs(local_datetime: str, time_zone: str):
    """Require a valid local date and time that resolves to one instant."""
    flag = FeatureFlag(
        feature_name="fra_submission_years",
        config={
            "activeYears": [2025],
            "scheduledRemovals": [
                {
                    "configKey": "activeYears",
                    "values": [2025],
                    "localDateTime": local_datetime,
                    "timeZone": time_zone,
                }
            ],
        },
    )

    with pytest.raises(ValidationError) as error:
        flag.clean()

    assert "config" in error.value.message_dict
