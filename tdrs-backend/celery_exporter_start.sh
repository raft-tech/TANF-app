#!/usr/bin/env bash

child_pid=
stop() {
    if [[ -n "$child_pid" ]]; then
        kill "$child_pid" 2>/dev/null
        wait "$child_pid" 2>/dev/null
    fi
    exit 0
}
trap stop TERM INT

# Retry the exporter independently so monitoring failures do not interrupt workers.
while true; do
    python -m tdpservice.celery_exporter &
    child_pid=$!
    wait "$child_pid"
    status=$?
    echo "ERROR: Celery exporter exited (status $status). Restarting in 10 seconds." >&2
    sleep 10 &
    child_pid=$!
    wait "$child_pid"
done
