"""The only module that talks to Docker.

Commands are built as fixed argument lists and run without a shell, and every
container name is checked against the allowlist first. No user input is ever
passed to a shell.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable, Iterable

from .config import ALLOWED_CONTAINERS


class DockerError(RuntimeError):
    pass


Runner = Callable[..., subprocess.CompletedProcess]


def _require_allowed(container: str) -> None:
    if container not in ALLOWED_CONTAINERS:
        raise DockerError(f"refusing to act on non-allowlisted container {container!r}")


class DockerCLI:
    def __init__(self, runner: Runner = subprocess.run, docker_bin: str = "docker") -> None:
        self._run_proc = runner
        self._bin = docker_bin

    def available(self) -> bool:
        return shutil.which(self._bin) is not None

    def _run(self, args: list[str], timeout: float) -> subprocess.CompletedProcess:
        try:
            return self._run_proc(
                [self._bin, *args], capture_output=True, text=True, timeout=timeout, check=False
            )
        except FileNotFoundError as exc:
            raise DockerError("docker CLI not found on PATH") from exc
        except subprocess.TimeoutExpired as exc:
            raise DockerError(f"`docker {args[0]}` timed out after {timeout:g}s") from exc

    def restart(self, container: str, stop_timeout: int = 5) -> str:
        """Restart (or start, if stopped) a container. Returns the command run."""
        _require_allowed(container)
        args = ["restart", "-t", str(int(stop_timeout)), container]
        proc = self._run(args, timeout=stop_timeout + 30)
        if proc.returncode != 0:
            raise DockerError(proc.stderr.strip() or f"docker restart exited {proc.returncode}")
        return "docker " + " ".join(args)

    def stats(self, containers: Iterable[str]) -> list[dict]:
        """One-shot `docker stats` for allowlisted containers (read-only)."""
        names = list(containers)
        for name in names:
            _require_allowed(name)
        proc = self._run(["stats", "--no-stream", "--format", "{{json .}}", *names], timeout=15)
        rows = []
        for line in proc.stdout.splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
        return rows
