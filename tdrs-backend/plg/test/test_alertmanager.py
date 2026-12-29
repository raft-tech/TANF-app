"""Verify Alertmanager's effective reminder and recovery settings."""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml


@pytest.fixture
def config() -> dict[str, Any]:
    """Read the same base configuration as the deployed Alertmanager."""
    path = Path(__file__).resolve().parents[1] / "alertmanager" / "alertmanager.yml"
    return yaml.safe_load(path.read_text())


def _matches(matcher: str, labels: dict[str, str]) -> bool:
    name, value = matcher.split("=", 1)
    if value.startswith("~"):
        return re.fullmatch(value[1:].strip('"'), labels.get(name, "")) is not None
    return labels.get(name, "") == value.strip('"')


def _routes(root: dict[str, Any], labels: dict[str, str]) -> Iterator[dict[str, Any]]:
    for route in root["routes"]:
        if all(_matches(matcher, labels) for matcher in route["matchers"]):
            yield route
            if not route.get("continue"):
                return


@pytest.mark.parametrize(
    ("alert", "severity", "expected"),
    [
        ("UpTime", "WARNING", {"dev-team-emails": "48h", "dev-mattermost": "48h"}),
        ("LowScrapeAvailability24h", "WARNING", {"dev-team-emails": "48h", "dev-mattermost": "48h"}),
        ("CeleryExporterUnavailable", "WARNING", {"dev-mattermost": "1h"}),
        ("CeleryWorkerDown", "WARNING", {"dev-mattermost": "1h"}),
        ("CeleryWorkerMetricsMissing", "WARNING", {"dev-mattermost": "1h"}),
        ("CeleryWorkerDown", "ERROR", {"admin-team-emails": "5m", "mattermost": "5m", "dev-team-emails": "5m"}),
    ],
)
def test_notification_cadence_and_recovery(
    config: dict[str, Any], alert: str, severity: str, expected: dict[str, str]
) -> None:
    """Check the effective reminders and initial and resolved delivery settings."""
    root = config["route"]
    routes = list(_routes(root, {"alertname": alert, "severity": severity}))
    assert len(routes) == len(expected)
    assert {route["receiver"]: route.get("repeat_interval", root["repeat_interval"])
            for route in routes} == expected
    receivers = {receiver["name"]: receiver for receiver in config["receivers"]}
    for route in routes:
        assert route.get("group_wait", root["group_wait"]) == "30s"
        assert route.get("group_interval", root["group_interval"]) == "5m"
        for kind, integrations in receivers[route["receiver"]].items():
            if kind.endswith("_configs"):
                assert all(integration["send_resolved"] for integration in integrations)


def test_inhibition_requires_matching_target_labels(config: dict[str, Any]) -> None:
    """Keep one target's outage from inhibiting a different environment or instance."""
    for rule in config["inhibit_rules"]:
        assert {"env", "job", "instance"} <= set(rule["equal"])
