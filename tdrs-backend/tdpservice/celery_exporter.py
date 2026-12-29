"""Export Celery worker and task metrics using the backend's locked runtime."""

import json
import logging
import os
import re
import signal
import ssl
from collections import Counter as WorkerCounts
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from time import monotonic
from types import FrameType
from typing import Any
from urllib.parse import quote, urlsplit

from celery import Celery
from kombu import Connection
from kombu.transport.redis import Channel
from kombu.utils.functional import LRUCache
from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    start_http_server,
)

from tdpservice.common.util import get_cloudgov_broker_db_numbers

logger = logging.getLogger(__name__)

SAMPLE_INTERVAL = 15
INSPECT_TIMEOUT = 2
REDIS_TIMEOUT = 3
SAMPLE_DEADLINE = 45
TASK_EVENTS = (
    "task-sent",
    "task-received",
    "task-started",
    "task-succeeded",
    "task-failed",
    "task-rejected",
    "task-revoked",
    "task-retried",
)
EXCEPTION_CLASS = re.compile(r"^([A-Za-z_][\w.]{0,127})\(")


@dataclass(frozen=True)
class ExporterConfig:
    """Broker and queues for the Celery app being monitored."""

    broker_url: str = field(repr=False)
    default_queue: str
    expected_queues: tuple[str, ...]

    @classmethod
    def from_environment(cls) -> "ExporterConfig":
        """Resolve the broker binding and the queues configured at worker startup."""
        if "VCAP_APPLICATION" in os.environ:
            app = json.loads(os.environ["VCAP_APPLICATION"])
            environment = app["name"].rsplit("-", 1)[-1]
            services = json.loads(os.environ["VCAP_SERVICES"])
            redis = services["aws-elasticache-redis"][0]["credentials"]
            database = get_cloudgov_broker_db_numbers(environment)["celery"]
            password = quote(redis["password"], safe="")
            broker = f"rediss://:{password}@{redis['host']}:{redis['port']}/{database}"
        else:
            environment = "celery"
            broker = os.getenv("CELERY_EXPORTER_BROKER_URL", "redis://redis-server:6379/0")

        url = urlsplit(broker)
        if url.scheme not in {"redis", "rediss"} or not url.hostname or url.query:
            raise ValueError("Expected a Redis broker URL without query options")

        default_queue = os.getenv("CELERY_TASK_DEFAULT_QUEUE", environment)
        worker_queues = os.getenv("CELERY_WORKER_QUEUES") or default_queue
        lifecycle_queue = os.getenv("CELERY_LIFECYCLE_QUEUE") or "lifecycle"
        queues = dict.fromkeys(queue.strip() for queue in worker_queues.split(","))
        if not default_queue or "" in queues:
            raise ValueError("Expected nonempty Celery queue names")
        queues[lifecycle_queue] = None
        return cls(broker, default_queue, tuple(queues))


class TaskMetrics:
    """Count task events without storing task arguments, results or tracebacks."""

    def __init__(self, registry: CollectorRegistry, default_queue: str) -> None:
        self.default_queue = default_queue
        self.worker_queues: dict[str, tuple[str, ...]] = {}
        self.tasks = LRUCache(limit=10_000)
        labels = ("name", "hostname", "queue_name")
        self.counters = {
            event: Counter(
                f"celery_{event.replace('-', '_')}",
                f"Number of Celery {event} events.",
                (*labels, "exception") if event == "task-failed" else labels,
                registry=registry,
            )
            for event in TASK_EVENTS
        }
        self.runtime = Histogram(
            "celery_task_runtime",
            "Runtime of successful Celery tasks in seconds.",
            labels,
            registry=registry,
        )

    def observe(self, event: dict[str, Any]) -> None:
        """Record a task event using the most recently known name and queue."""
        task_id = event["uuid"]
        worker = event["hostname"]
        kind = event["type"]
        previous_name, previous_queue = self.tasks.get(task_id, (None, None))
        name = event.get("name") or previous_name
        if not name:
            return
        queue = event.get("queue") or previous_queue or event.get("routing_key")
        self.tasks[task_id] = (name, queue)

        worker_queues = self.worker_queues.get(worker, ())
        inferred_queue = worker_queues[0] if len(worker_queues) == 1 else self.default_queue
        labels = (name, worker.rsplit("@", 1)[-1], queue or inferred_queue)
        self._record(kind, labels, event)

    def _record(
        self, kind: str, labels: tuple[str, str, str], event: dict[str, Any]
    ) -> None:
        # Seed both sides of the task failure ratio when the worker receives a task.
        if kind == "task-received":
            self.counters["task-failed"].labels(*labels, "")
            self.counters["task-succeeded"].labels(*labels)
        if kind == "task-failed":
            match = EXCEPTION_CLASS.match(event.get("exception") or "")
            self.counters[kind].labels(
                *labels, match.group(1) if match else "UnknownException"
            ).inc()
        else:
            self.counters[kind].labels(*labels).inc()
        if kind == "task-succeeded":
            self.runtime.labels(*labels).observe(event["runtime"])


class Exporter:
    """Expose current queue samples and task event counters."""

    def __init__(self, config: ExporterConfig) -> None:
        self.queues = config.expected_queues
        self.registry = CollectorRegistry()
        self.tasks = TaskMetrics(self.registry, config.default_queue)
        expected = Gauge(
            "celery_expected_queue",
            "Queue that the application expects Celery workers to serve.",
            ["queue_name"],
            registry=self.registry,
        )
        for queue in self.queues:
            expected.labels(queue).set(1)
        self.worker_count = Gauge(
            "celery_active_worker_count",
            "Celery workers that reported consuming from the queue.",
            ["queue_name"],
            registry=self.registry,
        )
        self.queue_length = Gauge(
            "celery_queue_length",
            "Messages waiting in the broker queue.",
            ["queue_name"],
            registry=self.registry,
        )

    def sample(self, app: Celery, inspector: Connection, channel: Channel) -> None:
        """Collect counts for every configured queue, including empty queues."""
        replies = app.control.inspect(connection=inspector, timeout=INSPECT_TIMEOUT)
        worker_queues = {
            worker: tuple(info["name"] for info in queues)
            for worker, queues in (replies.active_queues() or {}).items()
        }
        counts = WorkerCounts(queue for queues in worker_queues.values() for queue in queues)
        for queue in self.queues:
            # Kombu counts all Redis priority lists, including queues with no Redis key.
            self.queue_length.labels(queue).set(channel._size(queue))
            self.worker_count.labels(queue).set(counts[queue])
        self.tasks.worker_queues = worker_queues

    def serve(self, app: Celery, broker: str, address: str, port: int) -> None:
        """Subscribe and sample before opening HTTP, then keep the sample current."""
        with app.connection_for_write(broker) as inspector, app.connection_for_read(
            broker
        ) as connection:
            receiver = app.events.Receiver(
                connection,
                routing_key="task.#",
                handlers=dict.fromkeys(TASK_EVENTS, self.tasks.observe),
                accept=["json"],
            )
            receiver.connect_max_retries = 0
            with receiver.consumer_context(wakeup=False) as (events, channel, _):
                # Redis opens the subscription on the first drain, even on an idle broker.
                with suppress(TimeoutError):
                    events.drain_events(timeout=1)
                self.sample(app, inspector, channel)
                server, thread = start_http_server(port, addr=address, registry=self.registry)
                logger.info("Celery exporter ready on port %d (broker sample and task subscription)", port)
                try:
                    self._poll(app, inspector, events, channel, thread.is_alive)
                finally:
                    server.shutdown()
                    server.server_close()

    def _poll(
        self,
        app: Celery,
        inspector: Connection,
        events: Connection,
        channel: Channel,
        http_alive: Callable[[], bool],
    ) -> None:
        next_sample = monotonic() + SAMPLE_INTERVAL
        signal.alarm(SAMPLE_DEADLINE)
        while http_alive():
            if monotonic() >= next_sample:
                self.sample(app, inspector, channel)
                next_sample = monotonic() + SAMPLE_INTERVAL
                signal.alarm(SAMPLE_DEADLINE)
            with suppress(TimeoutError):
                events.drain_events(timeout=1)
        raise RuntimeError("HTTP listener stopped")


class BrokerSampleTimeout(RuntimeError):
    """The exporter stopped making progress while polling the broker."""


def _sample_deadline(_signal: int, _frame: FrameType | None) -> None:
    # Kombu can retry control publishes internally. Bound the age of served samples.
    raise BrokerSampleTimeout


def main() -> int:
    """Run until a failure requires the process supervisor to restart the exporter."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    # Kombu's default diagnostic for decode failures includes the raw event body.
    logging.getLogger("kombu.mixins").disabled = True
    try:
        config = ExporterConfig.from_environment()
        address = os.getenv("CELERY_EXPORTER_BIND", "0.0.0.0")
        port = int(os.getenv("CELERY_EXPORTER_PORT", "9808"))
    except (IndexError, KeyError, TypeError, ValueError) as error:
        logger.error(
            "Celery exporter configuration failed (%s). Check the Redis binding and queue settings.",
            type(error).__name__,
        )
        return 1

    verify_tls = urlsplit(config.broker_url).scheme == "rediss"
    app = Celery(
        "tdp-celery-exporter",
        set_as_current=False,
        broker_use_ssl=(
            {"ssl_cert_reqs": ssl.CERT_REQUIRED, "ssl_check_hostname": True}
            if verify_tls
            else False
        ),
        broker_connection_timeout=REDIS_TIMEOUT,
        broker_transport_options={
            "max_retries": 0,
            "socket_timeout": REDIS_TIMEOUT,
            "socket_connect_timeout": REDIS_TIMEOUT,
        },
    )
    try:
        # Publish inspection requests over the same explicit connection as the reply consumer.
        app.control.mailbox.producer_pool = None
        signal.signal(signal.SIGALRM, _sample_deadline)
        signal.alarm(SAMPLE_DEADLINE)
        Exporter(config).serve(app, config.broker_url, address, port)
    except Exception as error:
        logger.error(
            "Celery exporter stopped (%s). Check Redis connectivity, TLS trust and port %d.",
            type(error).__name__,
            port,
        )
        return 1
    finally:
        signal.alarm(0)
        app.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
