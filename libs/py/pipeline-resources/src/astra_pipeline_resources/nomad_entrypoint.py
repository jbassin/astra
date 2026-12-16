"""Entrypoint for dispatched Nomad ``dagster-run`` batch containers.

Reads the JSON dispatch payload written by Nomad (default ``/local/run_args.json``),
verifies it only invokes ``dagster api execute_run`` or ``dagster api resume_run``, and
runs ``sys.executable -m dagster api ...`` while forwarding ``SIGTERM``/``SIGINT`` to the
child process (ignoring any ``executable_path`` stored in a run's code origin).
"""

from __future__ import annotations

import json
import signal
import subprocess
import sys
from pathlib import Path
from types import FrameType

ALLOWED_SUBCOMMANDS = frozenset({"execute_run", "resume_run"})


def load_run_argv(payload_path: Path) -> list[str]:
    """Read and validate the Dagster CLI argv from a Nomad dispatch payload JSON file.

    Accepts either ``["dagster", "api", <subcmd>, ...]`` or
    ``[<executable>, "-m", "dagster", "api", <subcmd>, ...]`` (as produced by Dagster's
    ``ExecuteRunArgs.get_command_args()``) and normalizes to
    ``[sys.executable, "-m", "dagster", "api", <subcmd>, ...]``.
    """
    data = json.loads(payload_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise TypeError("dispatch payload must be a JSON object")
    argv = data.get("argv")
    if not isinstance(argv, list) or not all(isinstance(x, str) for x in argv):
        raise TypeError("dispatch payload 'argv' must be a list of strings")

    if len(argv) >= 3 and argv[:2] == ["dagster", "api"] and argv[2] in ALLOWED_SUBCOMMANDS:
        tail = argv[2:]
    elif (
        len(argv) >= 5 and argv[1:4] == ["-m", "dagster", "api"] and argv[4] in ALLOWED_SUBCOMMANDS
    ):
        tail = argv[4:]
    else:
        raise ValueError(
            f"refusing to run disallowed command prefix: {argv[:5]!r} "
            f"(allowed subcommands: {sorted(ALLOWED_SUBCOMMANDS)!r})"
        )
    return [sys.executable, "-m", "dagster", "api", *tail]


def main(args: list[str] | None = None) -> None:
    cli = sys.argv[1:] if args is None else args
    payload_path = Path(cli[0] if cli else "/local/run_args.json")
    argv = load_run_argv(payload_path)
    proc = subprocess.Popen(argv)

    def _forward(signum: int, _frame: FrameType | None) -> None:
        if proc.poll() is None:
            proc.send_signal(signum)

    signal.signal(signal.SIGTERM, _forward)
    signal.signal(signal.SIGINT, _forward)
    raise SystemExit(proc.wait())


if __name__ == "__main__":
    main()
