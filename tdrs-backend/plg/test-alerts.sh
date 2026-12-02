#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

run_tool() {
    local tool=$1 image=$2
    shift 2
    if command -v "$tool" >/dev/null; then
        "$tool" "$@"
    else
        docker run --rm --network none --entrypoint "/bin/$tool" \
            -v "$PWD:/work:ro" -w /work "$image" "$@"
    fi
}

run_tool promtool prom/prometheus:v2.54.1 check config prometheus/prometheus.yml
run_tool promtool prom/prometheus:v2.54.1 check config prometheus/prometheus.local.yml
run_tool promtool prom/prometheus:v2.54.1 test rules test/celery-rules.test.yml

run_tool amtool prom/alertmanager:v0.27.0 check-config alertmanager/alertmanager.yml

test_receivers() {
    local alert=$1 severity=$2 environment=$3 job=$4 receivers=$5
    run_tool amtool prom/alertmanager:v0.27.0 config routes test \
        --config.file=alertmanager/alertmanager.yml --verify.receivers="$receivers" \
        "alertname=$alert" "severity=$severity" "env=$environment" \
        "job=$job" "instance=$job.apps.internal:9808" service=tdp-celery
}

for alert in UpTime LowScrapeAvailability24h; do
    test_receivers "$alert" WARNING dev tdp-celery-develop dev-team-emails,dev-mattermost
done
for alert in CeleryExporterUnavailable CeleryWorkerDown CeleryWorkerMetricsMissing; do
    test_receivers "$alert" WARNING staging tdp-celery-staging dev-mattermost
    test_receivers "$alert" ERROR production tdp-celery-prod admin-team-emails,mattermost,dev-team-emails
done
test_receivers BackendDown CRITICAL production tdp-backend-prod admin-team-emails,mattermost,dev-team-emails
test_receivers OtherWarning WARNING dev tdp-celery-test dev-mattermost
