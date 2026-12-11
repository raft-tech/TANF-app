"""Exercise Bash process supervision without Redis or Django."""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
FAKE_SERVICE = """import json
import os
from pathlib import Path
import signal
import sys
import time

events = Path(os.environ['EVENTS'])
def record(event):
    with events.open('a') as stream:
        stream.write(json.dumps({'event': event, 'pid': os.getpid(), 'args': sys.argv[1:]}) + '\\n')
def stop(signum, frame):
    record('stopped')
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
already_started = events.exists()
record('started')
if os.environ.get('CRASH_FIRST') == '1' and not already_started:
    sys.exit(7)
if os.environ.get('EXIT_BEAT') == '1' and 'beat' in sys.argv:
    sys.exit(9)
while True:
    time.sleep(0.05)
"""


class CeleryProcessTests(unittest.TestCase):
    """Check restarts, exit propagation, and child cleanup."""

    def setUp(self) -> None:
        """Create isolated service executables and an event log."""
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.events = self.root / "events.jsonl"
        self.environment = {**os.environ, "EVENTS": str(self.events)}

    def executable(self, name: str, source: str) -> None:
        """Write a fake service with the current Python interpreter."""
        path = self.root / name
        path.write_text(f"#!{sys.executable}\n{source}")
        path.chmod(0o755)

    def start(self, script: Path, *args: str) -> subprocess.Popen:
        """Launch a script and ensure failed tests cannot leave children behind."""
        process = subprocess.Popen(
            ["bash", str(script), *args],
            cwd=self.root,
            env=self.environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )

        def cleanup() -> None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=3)

        self.addCleanup(cleanup)
        return process

    def wait_for_events(self, name: str, count: int) -> list[dict]:
        """Wait for observable service behavior with a bounded deadline."""
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            lines = self.events.read_text().splitlines() if self.events.exists() else []
            records = [json.loads(line) for line in lines]
            matches = [record for record in records if record["event"] == name]
            if len(matches) >= count:
                return matches
            time.sleep(0.02)
        self.fail(f"Did not observe {count} {name} events")

    def test_exporter_restarts_and_stops_its_child(self) -> None:
        """An exporter crash recovers, and termination leaves no exporter running."""
        self.executable("celery-exporter", FAKE_SERVICE)
        self.environment["CRASH_FIRST"] = "1"
        process = self.start(
            BACKEND / "scripts/supervise_celery_exporter.sh", "redis://example/0"
        )
        starts = self.wait_for_events("started", 2)
        self.assertNotEqual(starts[0]["pid"], starts[1]["pid"])
        self.assertIn("--retry-interval=5", starts[1]["args"])
        process.terminate()
        self.assertEqual(process.wait(timeout=3), 143)
        stopped = self.wait_for_events("stopped", 1)
        self.assertEqual(stopped[0]["pid"], starts[1]["pid"])
        with self.assertRaises(ProcessLookupError):
            os.kill(starts[1]["pid"], 0)

    def test_exporter_shutdown_during_restart_delay(self) -> None:
        """Termination interrupts the restart delay without launching another exporter."""
        self.executable("celery-exporter", FAKE_SERVICE)
        self.environment["CRASH_FIRST"] = "1"
        process = self.start(
            BACKEND / "scripts/supervise_celery_exporter.sh", "redis://example/0"
        )
        self.wait_for_events("started", 1)
        time.sleep(0.1)
        process.terminate()
        self.assertEqual(process.wait(timeout=3), 143)
        starts = self.wait_for_events("started", 1)
        self.assertEqual(len(starts), 1)

    def test_startup_cleans_up_children_when_beat_exits(self) -> None:
        """Beat's exit status propagates and workers and Flower terminate."""
        self.executable("celery", FAKE_SERVICE)
        self.executable("sleep", "import time\ntime.sleep(0.1)\n")
        self.environment["PATH"] = f'{self.root}:{os.environ["PATH"]}'
        self.environment["EXIT_BEAT"] = "1"
        process = self.start(BACKEND / "celery_start.sh", "local")
        self.assertEqual(process.wait(timeout=5), 9)
        starts = self.wait_for_events("started", 4)
        self.wait_for_events("stopped", 3)
        for record in starts:
            with self.assertRaises(ProcessLookupError):
                os.kill(record["pid"], 0)

    def test_startup_forwards_termination_to_all_children(self) -> None:
        """Container shutdown stops Beat, Flower, and both workers."""
        self.executable("celery", FAKE_SERVICE)
        self.executable("sleep", "import time\ntime.sleep(0.1)\n")
        self.environment["PATH"] = f'{self.root}:{os.environ["PATH"]}'
        process = self.start(BACKEND / "celery_start.sh", "local")
        starts = self.wait_for_events("started", 4)
        process.terminate()
        self.assertEqual(process.wait(timeout=3), 143)
        self.wait_for_events("stopped", 4)
        for record in starts:
            with self.assertRaises(ProcessLookupError):
                os.kill(record["pid"], 0)


if __name__ == "__main__":
    unittest.main()
