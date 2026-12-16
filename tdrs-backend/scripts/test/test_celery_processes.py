"""Exercise Celery startup and shutdown with stand-ins for the services."""

import os
import signal
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from time import monotonic, sleep

import pytest

START_SCRIPT = Path(__file__).resolve().parents[2] / "celery_start.sh"
CELERY_SERVICES = ("lifecycle", "worker1", "flower", "beat")
FAKE_CELERY = """\
import os
import signal
import sys
from pathlib import Path

args = sys.argv[1:]
service = args[args.index("-n") + 1].split("@", 1)[0] if "worker" in args else args[2]
events = Path(os.environ["CELERY_TEST_EVENTS"])

def stop(*_):
    (events / f"{service}.stopped").touch()
    sys.exit(0)

def fail(*_):
    sys.exit(9)

signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGUSR1, fail)
pid_file = events / f"{service}.pid"
pid_file.with_suffix(".tmp").write_text(str(os.getpid()))
pid_file.with_suffix(".tmp").replace(pid_file)
signal.pause()
"""


def wait_for_processes(directory: Path, services: tuple[str, ...]) -> dict[str, int]:
    """Wait for each stand-in to install its signal handlers and publish its PID."""
    pid_files = {service: directory / f"{service}.pid" for service in services}
    deadline = monotonic() + 5
    while monotonic() < deadline:
        if all(pid_file.exists() for pid_file in pid_files.values()):
            return {service: int(pid_file.read_text()) for service, pid_file in pid_files.items()}
        sleep(0.02)
    pytest.fail("Celery processes did not all start")


@pytest.mark.parametrize(
    ("stop_signal", "exit_status", "services"),
    [
        (None, 9, CELERY_SERVICES),
        (signal.SIGTERM, 143, CELERY_SERVICES),
        (signal.SIGINT, 130, CELERY_SERVICES),
        (signal.SIGTERM, 143, ("lifecycle", "worker1", "startup-delay")),
    ],
    ids=["beat-exit", "sigterm", "sigint", "sigterm-during-startup"],
)
def test_celery_start_stops_children(
    tmp_path: Path, stop_signal: signal.Signals | None, exit_status: int, services: tuple[str, ...],
) -> None:
    """Stop and reap the remaining services after Beat exits or the parent is signaled."""
    celery = tmp_path / "celery"
    celery.write_text(f"#!{sys.executable}\n{FAKE_CELERY}")
    celery.chmod(0o755)
    startup_delay = tmp_path / "sleep"
    delay_command = "exec celery -A unused startup-delay" if "startup-delay" in services else "exit 0"
    startup_delay.write_text(f"#!/bin/sh\n{delay_command}\n")
    startup_delay.chmod(0o755)
    env = {**os.environ, "CELERY_TEST_EVENTS": str(tmp_path), "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}

    with subprocess.Popen(["bash", str(START_SCRIPT), "local"], env=env, start_new_session=True) as parent:
        try:
            pids = wait_for_processes(tmp_path, services)
            expected_stops = set(pids)
            if stop_signal is None:
                os.kill(pids["beat"], signal.SIGUSR1)
                expected_stops.remove("beat")
            else:
                parent.send_signal(stop_signal)

            assert parent.wait(timeout=5) == exit_status
            assert {marker.stem for marker in tmp_path.glob("*.stopped")} == expected_stops
            for pid in pids.values():
                with pytest.raises(ProcessLookupError):
                    os.kill(pid, 0)
        finally:
            with suppress(ProcessLookupError):
                os.killpg(parent.pid, signal.SIGKILL)
            parent.wait(timeout=5)
