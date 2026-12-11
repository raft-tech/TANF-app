#!/usr/bin/env bash

echo "Starting celery"

if [[ $1 == "cloud" ]]; then
    echo "Starting Alloy"
    mkdir /home/vcap/app/alloy-data
    wget https://github.com/grafana/alloy/releases/download/v1.9.1/alloy-boringcrypto-linux-amd64.zip
    if ! unzip -a alloy-boringcrypto-linux-amd64.zip; then
        echo "ERROR: Failed to unzip Alloy"
    else
        rm -rf alloy-boringcrypto-linux-amd64.zip
        chmod +x alloy-boringcrypto-linux-amd64
        ./alloy-boringcrypto-linux-amd64 run --server.http.listen-addr=0.0.0.0:12345 --storage.path=/home/vcap/app/alloy-data /home/vcap/app/plg/alloy/alloy.config &
        echo "Alloy started (PID: $!)"
    fi

    bash ./celery_exporter_start.sh &
    exporter_supervisor_pid=$!
    trap 'kill "$exporter_supervisor_pid" 2>/dev/null; wait "$exporter_supervisor_pid" 2>/dev/null' EXIT
fi

# Celery worker config can be found here: https://docs.celeryq.dev/en/stable/userguide/workers.html#:~:text=The-,hostname,-argument%20can%20expand
CELERY_QUEUE_ARGS=()
if [[ -n "${CELERY_WORKER_QUEUES:-}" ]]; then
    CELERY_QUEUE_ARGS=(-Q "${CELERY_WORKER_QUEUES}")
fi
CELERY_LIFECYCLE_QUEUE="${CELERY_LIFECYCLE_QUEUE:-lifecycle}"

# Keep lifecycle monitoring independent from parsing. Otherwise a hung parser
# can occupy the only worker that is capable of declaring that parser STUCK.
celery -A tdpservice.settings worker --loglevel=INFO --pool=solo --without-gossip --without-mingle --without-heartbeat -Q "${CELERY_LIFECYCLE_QUEUE}" -n lifecycle@%h &
celery -A tdpservice.settings worker --loglevel=INFO --concurrency=1 --max-tasks-per-child=100 "${CELERY_QUEUE_ARGS[@]}" -n worker1@%h & # tune -c ?
sleep 5

# TODO: Uncomment the following line to add flower service when memory limitation is resolved
celery -A tdpservice.settings flower --port=8080 &
celery -A tdpservice.settings beat -l info --scheduler django_celery_beat.schedulers:DatabaseScheduler
