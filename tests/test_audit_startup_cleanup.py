import importlib
import pathlib
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bin"))
a = importlib.import_module("audit_latency")


class Failure(RuntimeError):
    pass


class P:
    def __init__(self, status: int | None = None) -> None:
        self.status = status

    def poll(self) -> int | None:
        return self.status


class AuditStartupCleanup(unittest.TestCase):
    def run_case(self, fail: str | None = None) -> None:
        stages = []
        group = []

        class PG:
            def __init__(self) -> None:
                self.stopped = 0
                self.base = None
                group.append(self)

            def start(self, argv: list[str]) -> P:
                name = pathlib.Path(argv[1]).name
                stage = {
                    "bci_bridge_runtime.py": "bridge",
                    "bci_inference_daemon.py": "inference",
                    "bci_signal_simulator.py": "simulator",
                }[name]
                stages.append(stage)
                if stage == "bridge":
                    self.base = pathlib.Path(
                        argv[argv.index("--socket") + 1]
                    ).parent.parent
                if fail == stage:
                    raise Failure(stage)
                return P(1 if fail == stage + "_exit" else None)

            def stop(self) -> None:
                self.stopped += 1
                assert (
                    self.base is not None and self.base.is_dir()
                ), "cleanup after temporary directory removed"
                stages.append("stop")

        def wait(path: pathlib.Path, *_args: object) -> None:
            stage = (
                "socket" if pathlib.Path(path).name == "secure.sock" else "telemetry"
            )
            stages.append(stage)
            if fail == stage:
                raise Failure(stage)

        def collect(
            *_args: object, **_kwargs: object
        ) -> tuple[list[float], int, int, float]:
            stages.append("collect")
            if fail == "collect":
                raise Failure("collect")
            return [1.0, 2.0], 10, 12, 1.0

        with (
            patch.object(a, "ProcessGroup", PG),
            patch.object(a, "wait_for", wait),
            patch.object(a, "collect_telemetry", collect),
        ):
            if fail in ["bridge_exit", "inference_exit"]:
                with self.assertRaises(RuntimeError):
                    a.run_phase(ROOT, 1.0, False, 16)
            elif fail:
                with self.assertRaisesRegex(Failure, fail):
                    a.run_phase(ROOT, 1.0, False, 16)
            else:
                result = a.run_phase(ROOT, 1.0, False, 16)
                self.assertEqual(result["frames"], 2)
            self.assertEqual(group[0].stopped, 1, stages)
            self.assertEqual(stages[-1], "stop", stages)
            self.assertFalse(group[0].base.exists())

    def test_bridge_start(self) -> None:
        self.run_case("bridge")

    def test_socket_wait(self) -> None:
        self.run_case("socket")

    def test_inference_start(self) -> None:
        self.run_case("inference")

    def test_simulator_start(self) -> None:
        self.run_case("simulator")

    def test_telemetry_wait(self) -> None:
        self.run_case("telemetry")

    def test_collect(self) -> None:
        self.run_case("collect")

    def test_bridge_exit(self) -> None:
        self.run_case("bridge_exit")

    def test_inference_exit(self) -> None:
        self.run_case("inference_exit")

    def test_success(self) -> None:
        self.run_case()

    def test_kill_reaped(self) -> None:
        class Owned:
            pid = 987

            def __init__(self) -> None:
                self.waits = []
                self.status = None

            def poll(self) -> int | None:
                return self.status

            def wait(self, timeout: float) -> int:
                self.waits.append(timeout)
                if len(self.waits) == 1:
                    raise subprocess.TimeoutExpired("synthetic", timeout)
                self.status = -9
                return self.status

        p = Owned()
        pg = a.ProcessGroup()
        pg.procs = [p]
        sent = []

        def kill(pid: int, sig: int) -> None:
            sent.append((pid, sig))

        with patch.object(a.os, "killpg", kill, create=True):
            pg.stop()
        self.assertEqual(
            [sig for pid, sig in sent], [a.signal.SIGTERM, a.signal.SIGKILL]
        )
        self.assertEqual(len(p.waits), 2)
        self.assertEqual(p.status, -9)


if __name__ == "__main__":
    unittest.main(verbosity=2)
