"""Developer operations are limited to this checkout and fixed command forms."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

from .extensions import expose

ROOT = Path(__file__).resolve().parents[1]


def _collect(args, timeout):
    """Drain child output as it arrives. Keep at most the first and last 4 KiB."""
    import os
    from threading import Thread

    first, tail = bytearray(), bytearray()
    read, write = os.pipe()

    def drain():
        with os.fdopen(read, "rb", buffering=0) as stream:
            while block := stream.read(8192):
                first.extend(block[: 4096 - len(first)])
                tail.extend(block)
                del tail[:-4096]

    reader = Thread(target=drain, daemon=True)
    reader.start()
    try:
        result = subprocess.run(
            args,
            check=False,
            cwd=ROOT,
            stdin=subprocess.DEVNULL,
            stdout=write,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
    finally:
        os.close(write)
        reader.join(timeout=1)
    return (
        result.returncode,
        first.decode("utf8", "replace"),
        tail.decode("utf8", "replace"),
    )


def _run(args, timeout=8, *, empty_on_miss=False):
    code, output, _ = _collect(args, timeout)
    if code == 1 and empty_on_miss:
        return []
    if code:
        raise RuntimeError("Command failed with exit code " + str(code))
    return output[:1400]


def _git(*args):
    return _run(
        [
            "git",
            "--no-pager",
            "--no-optional-locks",
            *(["--literal-pathspecs"] if args[0] != "grep" else []),
            "-c",
            "core.fsmonitor=false",
            *args,
        ],
        empty_on_miss=args[0] == "grep",
    )


def _source(filename):
    if not re.fullmatch(r"[\w./-]+\.(py|rs|md|toml|txt)", filename):
        raise ValueError("Source filename required")
    if any(p.startswith(".") for p in filename.split("/")):
        raise ValueError("Hidden paths unsupported")
    p = (ROOT / filename).resolve()
    if not p.is_relative_to(ROOT) or not p.is_file():
        raise ValueError("Outside checkout")
    _git("ls-files", "--error-unmatch", "--", filename)
    return filename


@expose("projects|repositories")
def list_projects():
    """List approved development projects in SEVEN."""
    return [str(ROOT), str(ROOT / "Desktop")]


@expose("code|implementation|function")
def search_code(query: str):
    """Search tracked Python and Rust files for literal text."""
    if len(query.strip()) < 3:
        raise ValueError("Use three or more characters")
    return _git(
        "grep",
        "-n",
        "-I",
        "-F",
        "-m",
        "2",
        "-e",
        query,
        "--",
        "*.py",
        "*.rs",
    )


@expose("structure|tree|project")
def get_project_structure():
    """List top-level tracked files and folders in HEAD."""
    return _git("ls-tree", "--name-only", "HEAD")


@expose("changes|diff|git")
def git_diff(filename: str):
    """Show changes against HEAD for one tracked source file."""
    return _git(
        "diff", "--no-ext-diff", "--no-textconv", "HEAD", "--", _source(filename)
    )


@expose("branches|branch")
def git_branches():
    """List local Git branches."""
    return _git("branch", "--list", "--no-color")


@expose("blame|author")
def git_blame(filename: str, line: int):
    """Show Git attribution for a source line."""
    if line < 1:
        raise ValueError("Positive line required")
    return _git("blame", "-L", f"{line},{line}", "--", _source(filename))


@expose("tests|pytest", "change")
def run_tests(suite: str = "tools"):
    """Execute trusted checkout Python code with local privileges. Suite tools, voice or agent."""
    path = {
        "tools": "tests/tools",
        "voice": "tests/test_voice.py",
        "agent": "tests/agent",
    }[suite]
    code, _, tail = _collect(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", path], 90
    )
    from ToolCalling.tool_result import ToolResult

    return ToolResult(
        "succeeded" if not code else "failed",
        "pytest exited",
        data=tail[-1200:],
    )


@expose("dependencies|dependency|requirements")
def get_dependency_info():
    """Read SEVEN Python requirements."""
    return [
        s
        for s in (ROOT / "requirements.txt").read_text("utf8").splitlines()
        if s and not s.startswith("#")
    ]


def _docker(*args):
    exe = shutil.which("docker.exe")
    if not exe:
        raise ValueError("Install Docker Desktop")
    return _run([exe, "--host", "npipe:////./pipe/docker_engine", *args])


@expose("docker|containers")
def docker_list_containers():
    """List local Windows Docker engine containers."""
    return _docker("ps", "-a", "--format", "{{.ID}} {{.Names}} {{.Status}}")


@expose("docker|logs")
def docker_logs(container: str):
    """Read last 20 local Docker log lines. Logs may include secrets."""
    if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,100}", container):
        raise ValueError("Invalid container")
    return _docker("logs", "--tail", "20", container)


@expose("port|listening|ports")
def get_port_usage(port: int):
    """Identify local TCP listeners on a specified port."""
    import psutil

    if not 1 <= port <= 65535:
        raise ValueError("Invalid port")
    return [
        (c.pid, psutil.Process(c.pid).name() if c.pid else "system")
        for c in psutil.net_connections("tcp")
        if c.status == "LISTEN" and c.laddr.port == port
    ]
