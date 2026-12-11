#!/usr/bin/env bash

BACKGROUND_PIDS=()

stop_background_processes() {
    trap '' TERM INT
    if [[ ${#BACKGROUND_PIDS[@]} -gt 0 ]]; then
        kill "${BACKGROUND_PIDS[@]}" 2>/dev/null || true
        for child_pid in "${BACKGROUND_PIDS[@]}"; do
            wait "$child_pid" 2>/dev/null || true
        done
    fi
}

trap stop_background_processes EXIT
trap 'exit 143' TERM
trap 'exit 130' INT

echo "Starting celery"

if [[ $1 == "cloud" ]]; then
    # Build the broker URL with TLS scheme and correct DB number (matching cloudgov.py logic)
    REDIS_BASE=$(echo $VCAP_SERVICES | jq -r '."aws-elasticache-redis"[0].credentials | "rediss://:\(.password)@\(.host):\(.port)"')
    ENV_NAME=$(echo $VCAP_APPLICATION | jq -r '.application_name | split("-") | last')
    # Running python method, to not duplicate logic for determining the DB number
    BROKER_DB=$(python -c "from tdpservice.common.util import get_cloudgov_broker_db_numbers; print(get_cloudgov_broker_db_numbers('${ENV_NAME}')['celery'])")
    REDIS_URI="${REDIS_BASE}/${BROKER_DB}"

    # Log the broker config (redact password)
    echo "REDIS_URI: $(echo $REDIS_URI | sed 's/:.*@/:\/\/***@/')"
    echo "ENV_NAME: ${ENV_NAME}, BROKER_DB: ${BROKER_DB}"

    if [[ -z "$REDIS_BASE" || "$REDIS_BASE" == "rediss://:@:" ]]; then
        echo "ERROR: Failed to extract Redis credentials from VCAP_SERVICES"
        exit 1
    fi
    if [[ -z "$BROKER_DB" ]]; then
        echo "ERROR: Failed to determine broker DB number for env '${ENV_NAME}'"
        exit 1
    fi

    echo "Starting Alloy"
    mkdir /home/vcap/app/alloy-data
    wget https://github.com/grafana/alloy/releases/download/v1.9.1/alloy-boringcrypto-linux-amd64.zip
    if ! unzip -a alloy-boringcrypto-linux-amd64.zip; then
        echo "ERROR: Failed to unzip Alloy"
    else
        rm -rf alloy-boringcrypto-linux-amd64.zip
        chmod +x alloy-boringcrypto-linux-amd64
        ./alloy-boringcrypto-linux-amd64 run --server.http.listen-addr=0.0.0.0:12345 --storage.path=/home/vcap/app/alloy-data /home/vcap/app/plg/alloy/alloy.config &
        BACKGROUND_PIDS+=("$!")
        echo "Alloy started (PID: $!)"
    fi

    echo "Starting the Celery Exporter"
    if ! curl -fL https://github.com/danihodovic/celery-exporter/releases/download/latest/celery-exporter -o ./celery-exporter; then
        echo "ERROR: Failed to download celery-exporter"
    else
        chmod +x ./celery-exporter
        bash ./scripts/supervise_celery_exporter.sh "$REDIS_URI" &
        BACKGROUND_PIDS+=("$!")
        echo "Celery Exporter supervisor started (PID: $!)"
    fi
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
BACKGROUND_PIDS+=("$!")
celery -A tdpservice.settings worker --loglevel=INFO --concurrency=1 --max-tasks-per-child=100 "${CELERY_QUEUE_ARGS[@]}" -n worker1@%h & # tune -c ?
BACKGROUND_PIDS+=("$!")
sleep 5

# TODO: Uncomment the following line to add flower service when memory limitation is resolved
celery -A tdpservice.settings --broker="$REDIS_URI" flower --port=8080 &
BACKGROUND_PIDS+=("$!")
# Waiting on Beat lets Bash forward shutdown signals promptly to every child.
celery -A tdpservice.settings beat -l info --scheduler django_celery_beat.schedulers:DatabaseScheduler &
BACKGROUND_PIDS+=("$!")
wait "$!"
