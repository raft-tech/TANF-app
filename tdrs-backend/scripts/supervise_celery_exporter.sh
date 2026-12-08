#!/usr/bin/env bash

child_pid=""

stop_child() {
    trap '' TERM INT
    if [[ -n "$child_pid" ]]; then
        kill "$child_pid" 2>/dev/null || true
        wait "$child_pid" 2>/dev/null || true
    fi
}

trap stop_child EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

while true; do
    ./celery-exporter --broker-url="$1" --port 9808 --retry-interval=5 &
    child_pid=$!
    echo "Celery Exporter started (PID: ${child_pid})"

    wait "$child_pid"
    exit_status=$?
    child_pid=""
    echo "Celery Exporter exited with status ${exit_status}; restarting in 5 seconds"

    # Track the delay too so shutdown can interrupt either waiting state.
    sleep 5 &
    child_pid=$!
    wait "$child_pid"
    child_pid=""
done
