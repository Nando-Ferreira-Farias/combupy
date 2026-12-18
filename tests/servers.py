"""Servers that the tests run in processes of their own, such as `combupy runserver`, which blocks
until it is stopped: `serving` starts one and waits until it answers, and stops whatever is left
of it afterwards. The tests of `runserver` and the runnable docs' reader use them."""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx2

READY_TIMEOUT = 30.0
"""How long a server may take to start answering, or to stop, in seconds."""


@dataclass
class Server:
    """A running server."""

    process: subprocess.Popen[str]
    url: str
    """The URL of the address it serves, without a trailing slash."""
    output: Path
    """The file that what it prints to its standard output and error goes to."""

    def get(self, path: str) -> httpx2.Response:
        return httpx2.get(f"{self.url}{path}", timeout=5)

    def printed(self) -> str:
        """What the server has printed so far."""
        return self.output.read_text()

    def wait_until_answering(
        self, path: str = "/openapi.json", *, timeout: float = READY_TIMEOUT
    ) -> None:
        """Wait until the server answers a request for `path` with 200 OK. Raises AssertionError
        when it exits first, or doesn't answer within `timeout` seconds."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise AssertionError(f"the server exited:\n{self.printed()}")
            try:
                if self.get(path).status_code == 200:
                    return
            except httpx2.TransportError:  # Not serving yet, or reloading.
                pass
            time.sleep(0.1)
        raise AssertionError(f"the server didn't answer {path} in {timeout} s:\n{self.printed()}")

    def stop(self) -> tuple[int, str]:
        """Stop the server as Ctrl+C does, and return its exit code and what it printed."""
        self.process.send_signal(signal.SIGINT)
        self.process.wait(timeout=READY_TIMEOUT)
        return self.process.returncode, self.printed()


@contextmanager
def serving(
    command: Sequence[str | Path],
    *,
    url: str,
    cwd: Path,
    output: Path,
    environment: Mapping[str, str] | None = None,
) -> Iterator[Server]:
    """Run `command`, a server of `url`, in `cwd`, with what it prints going to the file `output`,
    until it answers. Whatever is still running of it is killed afterwards."""
    with output.open("w") as printed:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=environment,
            stdout=printed,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,  # So that the server's processes can be killed together.
        )
    try:
        server = Server(process, url, output)
        server.wait_until_answering()
        yield server
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])
