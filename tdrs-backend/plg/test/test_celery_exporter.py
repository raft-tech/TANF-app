"""Exercise the Celery metrics exporter and its Cloud.gov supervisor."""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from secrets import token_urlsafe
from time import monotonic, sleep
from typing import Any
from urllib.error import URLError
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen

import pytest
from celery import Celery, current_app
from prometheus_client import CollectorRegistry, generate_latest
from prometheus_client.parser import text_string_to_metric_families
from redis import Redis
from redis.exceptions import RedisError

from tdpservice.celery_exporter import ExporterConfig, TaskMetrics

BACKEND = Path(__file__).resolve().parents[2]
EXPORTER = [sys.executable, "-m", "tdpservice.celery_exporter"]


def _cloud_environment(host: str, port: int, password: str) -> dict[str, str]:
    return {
        "VCAP_APPLICATION": json.dumps({"name": "tdp-celery-staging"}),
        "VCAP_SERVICES": json.dumps(
            {"aws-elasticache-redis": [
                {"credentials": {"host": host, "port": port, "password": password}}
            ]}
        ),
    }


def test_cloud_broker_and_expected_queue_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use the application's broker database and configured worker queues."""
    password = token_urlsafe(8) + ":@/+#%"
    for name, value in _cloud_environment("redis.example.test", 6380, password).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("CELERY_TASK_DEFAULT_QUEUE", "staging-main")
    monkeypatch.setenv("CELERY_WORKER_QUEUES", "staging-main,reports,staging-main")
    monkeypatch.setenv("CELERY_LIFECYCLE_QUEUE", "file-lifecycle")
    monkeypatch.setenv("CELERY_EXPORTER_BROKER_URL", "redis://elsewhere:6379/0")

    config = ExporterConfig.from_environment()
    broker = urlsplit(config.broker_url)
    assert (broker.scheme, broker.hostname, broker.port, broker.path) == (
        "rediss", "redis.example.test", 6380, "/3"
    )
    assert unquote(broker.password) == password
    assert password not in repr(config)
    assert config.default_queue == "staging-main"
    assert config.expected_queues == ("staging-main", "reports", "file-lifecycle")


def test_failed_task_metrics_exclude_payloads() -> None:
    """Export the exception class and task labels without including task data."""
    registry = CollectorRegistry()
    metrics = TaskMetrics(registry, "celery")
    event = {
        "uuid": "test-task",
        "hostname": "lifecycle@instance",
        "name": "example.task",
        "queue": "lifecycle",
    }
    metrics.observe(event | {"type": "task-received", "args": "sample-intake-data"})
    metrics.observe(event | {
        "type": "task-failed",
        "exception": "ValueError('sample-intake-data')",
        "traceback": "sample-intake-data",
    })
    assert registry.get_sample_value("celery_task_failed_total", {
        "name": "example.task", "hostname": "instance",
        "queue_name": "lifecycle", "exception": "ValueError",
    }) == 1
    assert b"sample-intake-data" not in generate_latest(registry)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _exporter_environment(port: int) -> dict[str, str]:
    env = {
        key: value for key, value in os.environ.items()
        if not key.startswith(("VCAP_", "CELERY_", "SSL_CERT_"))
    }
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env['PATH']}"
    env["CELERY_EXPORTER_BIND"] = "127.0.0.1"
    env["CELERY_EXPORTER_PORT"] = str(port)
    return env


def _wait_for(
    check: Callable[[], bool],
    description: str,
    timeout: float = 55,
    debug: Callable[[], str] | None = None,
) -> None:
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        if check():
            return
        sleep(0.2)
    details = f"\n{debug()}" if debug else ""
    pytest.fail(f"Timed out waiting for {description}{details}")


def _scrape(port: int) -> str:
    try:
        with urlopen(f"http://127.0.0.1:{port}/metrics", timeout=1) as response:
            return response.read().decode()
    except (URLError, TimeoutError, ConnectionError):
        return ""


def _metric(port: int, metric_name: str, **labels: str) -> float | None:
    return next(
        (
            sample.value
            for family in text_string_to_metric_families(_scrape(port))
            for sample in family.samples
            if sample.name == metric_name and sample.labels.items() >= labels.items()
        ),
        None,
    )


def _redis_ready(client: Redis) -> bool:
    try:
        return client.ping()
    except RedisError:
        return False


@contextmanager
def _process(command: list[str], **kwargs: Any) -> Iterator[subprocess.Popen]:
    with subprocess.Popen(command, start_new_session=True, **kwargs) as process:
        try:
            yield process
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)


def _redis_command() -> list[str]:
    redis_server = shutil.which("redis-server")
    if not redis_server:
        pytest.skip("An isolated Redis server binary is required")
    return [redis_server, "--bind", "127.0.0.1", "--save", "", "--appendonly", "no"]


def _verify_task_metrics(
    port: int, app: Celery, debug: Callable[[], str] | None = None
) -> None:
    task = {"name": "celery.accumulate", "queue_name": "lifecycle"}
    result = app.send_task(task["name"], args=[2], queue=task["queue_name"])
    result.get(timeout=15)
    _wait_for(
        lambda: _metric(port, "celery_task_succeeded_total", **task) == 1,
        "a successful task event",
        debug=debug,
    )
    assert _metric(port, "celery_task_received_total", **task) == 1
    assert _metric(port, "celery_task_runtime_count", **task) == 1


def _format_exporter_debug_info(log: Path, worker_log: Path, metrics_port: int) -> str:
    celery_metrics = "\n".join(
        line for line in _scrape(metrics_port).splitlines()
        if line.startswith("celery_")
    )
    return (
        f"--- exporter.log ---\n{log.read_text()[-2000:]}\n"
        f"--- worker.log ---\n{worker_log.read_text()[-2000:]}\n"
        f"--- celery metrics ---\n{celery_metrics}"
    )


def test_exporter_recovers_with_live_workers(tmp_path: Path) -> None:
    """Serve idle and task metrics, recover from a Redis outage and restart on exit."""
    previous_app = current_app._get_current_object()
    redis_port, metrics_port = _free_port(), _free_port()
    redis = _redis_command() + ["--port", str(redis_port)]
    url = f"redis://127.0.0.1:{redis_port}/0"
    env = _exporter_environment(metrics_port) | {"CELERY_EXPORTER_BROKER_URL": url}
    client = Redis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5)
    worker_command = [
        sys.executable, "-m", "celery", "worker", "--loglevel=ERROR", "--pool=solo",
        "--without-heartbeat", "--without-gossip", "--without-mingle",
        "-Q", "celery,lifecycle,retired", "-n", "test-worker@%h", "-E",
    ]
    log = tmp_path / "exporter.log"
    worker_log = tmp_path / "worker.log"

    def _debug_info() -> str:
        return _format_exporter_debug_info(log, worker_log, metrics_port)

    with (
        log.open("w") as output,
        worker_log.open("w") as worker_output,
        _process(redis, cwd=tmp_path, stdout=subprocess.DEVNULL) as broker,
        _process(
            worker_command, cwd=BACKEND,
            env=env | {"CELERY_BROKER_URL": url, "CELERY_RESULT_BACKEND": url},
            stdout=worker_output, stderr=worker_output,
        ) as worker,
        _process(
            ["bash", "./celery_exporter_start.sh"], cwd=BACKEND, env=env,
            stdout=output, stderr=output,
        ) as supervisor,
        Celery(
            "exporter-test",
            set_as_current=False,
            broker=url,
            backend=url,
            task_protocol=1,
            task_send_sent_event=True,
        ) as app,
    ):
        _wait_for(lambda: _metric(metrics_port, "celery_active_worker_count", queue_name="celery") == 1,
                  "an idle worker on the main queue", debug=_debug_info)
        assert _metric(metrics_port, "celery_active_worker_count", queue_name="lifecycle") == 1
        assert _metric(metrics_port, "celery_queue_length", queue_name="lifecycle") == 0
        assert _metric(metrics_port, "celery_expected_queue", queue_name="retired") is None
        _verify_task_metrics(metrics_port, app, debug=_debug_info)

        broker.terminate()
        broker.wait(timeout=5)
        _wait_for(lambda: "Celery exporter stopped" in log.read_text() and not _scrape(metrics_port),
                  "the exporter to stop serving on broker loss", debug=_debug_info)
        with _process(redis, cwd=tmp_path, stdout=subprocess.DEVNULL):
            _wait_for(lambda: _redis_ready(client), "Redis recovery", debug=_debug_info)
            _wait_for(lambda: _metric(metrics_port, "celery_active_worker_count", queue_name="celery") == 1,
                      "worker metrics after broker recovery", debug=_debug_info)
            _verify_task_metrics(metrics_port, app, debug=_debug_info)
            child = subprocess.check_output(["pgrep", "-P", str(supervisor.pid)], text=True)
            os.kill(int(child), signal.SIGKILL)
            _wait_for(lambda: "exited (status 137)" in log.read_text() and not _scrape(metrics_port),
                      "the supervisor to see an unexpected exit", debug=_debug_info)
            _wait_for(lambda: _metric(metrics_port, "celery_active_worker_count", queue_name="celery") == 1,
                      "worker metrics after exporter restart", debug=_debug_info)
            worker.terminate()
            worker.wait(timeout=10)
            _wait_for(lambda: _metric(metrics_port, "celery_active_worker_count", queue_name="celery") == 0,
                      "a zero count on the expected queue after worker loss", debug=_debug_info)
            assert _metric(metrics_port, "celery_expected_queue", queue_name="celery") == 1

    assert current_app._get_current_object() is previous_app


def test_exporter_checks_redis_certificate_and_hostname(tmp_path: Path) -> None:
    """Reach TLS Redis with the trusted hostname and reject the wrong hostname."""
    redis = _redis_command()
    if not shutil.which("openssl"):
        pytest.skip("OpenSSL is required to generate an isolated Redis certificate")
    redis_port, metrics_port = _free_port(), _free_port()
    cert, key = tmp_path / "cert.pem", tmp_path / "key.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
         "-keyout", str(key), "-out", str(cert)],
        check=True, capture_output=True,
    )
    password = token_urlsafe(8) + ":@/"
    command = redis + [
        "--port", "0", "--tls-port", str(redis_port), "--tls-cert-file", str(cert),
        "--tls-key-file", str(key), "--tls-auth-clients", "no", "--requirepass", password,
    ]
    env = _exporter_environment(metrics_port) | {"SSL_CERT_FILE": str(cert)}
    log = tmp_path / "tls-exporter.log"
    with _process(command, cwd=tmp_path, stdout=subprocess.DEVNULL):
        with (
            log.open("w") as output,
            _process(
                EXPORTER, cwd=BACKEND, env=env | _cloud_environment("localhost", redis_port, password),
                stdout=output, stderr=output,
            ),
        ):
            _wait_for(lambda: _metric(metrics_port, "celery_active_worker_count", queue_name="staging") == 0,
                      "a validated TLS connection and an empty queue sample", timeout=10)
        assert "ready on port" in log.read_text()

        for host, trust in (("127.0.0.1", env), ("localhost", _exporter_environment(metrics_port))):
            failure = subprocess.run(
                EXPORTER, cwd=BACKEND, env=trust | _cloud_environment(host, redis_port, password),
                capture_output=True, text=True, timeout=10,
            )
            assert failure.returncode == 1
            assert "Check Redis connectivity, TLS trust" in failure.stderr
            assert password not in failure.stderr
            assert "Traceback" not in failure.stderr


def test_wait_for_timeout_formats_debug_info(tmp_path: Path, monkeypatch) -> None:
    """Verify _wait_for fails with formatted exporter/worker/metrics debug output on timeout."""
    log = tmp_path / "exporter.log"
    worker_log = tmp_path / "worker.log"
    log.write_text("exporter boot")
    worker_log.write_text("worker ready")
    monkeypatch.setattr(
        f"{__name__}._scrape",
        lambda _port: "celery_active_worker_count 1\nother_metric 0\n",
    )

    with pytest.raises(pytest.fail.Exception) as exc_info:
        _wait_for(
            lambda: False,
            "unreachable condition",
            timeout=0.01,
            debug=lambda: _format_exporter_debug_info(log, worker_log, 9999),
        )

    message = str(exc_info.value)
    assert "Timed out waiting for unreachable condition" in message
    assert "exporter boot" in message
    assert "worker ready" in message
    assert "celery_active_worker_count 1" in message
    assert "other_metric" not in message
