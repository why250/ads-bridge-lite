"""Build and verify the installed, typed SDK distribution without network access."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONSUMER_FIXTURE = PROJECT_ROOT / "tests" / "typing" / "sdk_consumer.py"
MYPY_CONFIG = PROJECT_ROOT / "tests" / "typing" / "mypy.ini"

_IMPORT_AUDIT = r"""
import json
import os
import sys
import threading

events = []
write_flags = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC

def audit(event, arguments):
    if event == "open":
        mode = arguments[1]
        flags = arguments[2]
        mode_writes = isinstance(mode, str) and any(marker in mode for marker in "wax+")
        flag_writes = isinstance(flags, int) and bool(flags & write_flags)
        if mode_writes or flag_writes:
            events.append(event)
    elif event in {
        "socket.bind",
        "socket.connect",
        "socket.getaddrinfo",
        "subprocess.Popen",
        "os.system",
        "os.mkdir",
        "os.remove",
        "os.rename",
        "os.rmdir",
    }:
        events.append(event)

before_threads = threading.active_count()
sys.addaudithook(audit)
import ads_bridge.sdk as sdk
import ads_bridge
after_threads = threading.active_count()
print(json.dumps({
    "events": events,
    "before_threads": before_threads,
    "after_threads": after_threads,
    "sdk_exports": sdk.__all__,
    "version": ads_bridge.__version__,
}, sort_keys=True))
"""


def _run(
    command: list[str], *, cwd: Path, environment: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    try:
        completed = subprocess.run(
            command,
            cwd=cwd,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict",
            timeout=180,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        rendered = subprocess.list2cmdline(command)
        raise RuntimeError(f"distribution check timed out: {rendered}") from exc
    if completed.returncode != 0:
        rendered = subprocess.list2cmdline(command)
        raise RuntimeError(f"distribution check failed: {rendered}\n{completed.stdout}{completed.stderr}")
    return completed


def _venv_python(venv: Path) -> Path:
    if os.name == "nt":
        return venv / "Scripts" / "python.exe"
    return venv / "bin" / "python"


def _clean_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment.pop("PYTHONHOME", None)
    environment.pop("PYTHONPATH", None)
    environment.pop("MYPYPATH", None)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


def _validate_wheel(wheel: Path) -> None:
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
    required = {"ads_bridge/__init__.py", "ads_bridge/sdk.py", "ads_bridge/py.typed"}
    missing = sorted(required - names)
    if missing:
        raise RuntimeError(f"wheel is missing required SDK files: {missing}")
    forbidden = sorted(name for name in names if name.endswith((".pyc", ".pyo")) or "/tests/" in name)
    if forbidden:
        raise RuntimeError(f"wheel contains forbidden generated or test files: {forbidden}")


def _stage_distribution_source(scratch: Path) -> Path:
    source_tree = scratch / "source"
    package_target = source_tree / "src" / "ads_bridge"
    package_target.parent.mkdir(parents=True)
    shutil.copy2(PROJECT_ROOT / "pyproject.toml", source_tree / "pyproject.toml")
    shutil.copy2(PROJECT_ROOT / "README.md", source_tree / "README.md")
    shutil.copytree(
        PROJECT_ROOT / "src" / "ads_bridge",
        package_target,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )
    return source_tree


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--build-python",
        default=sys.executable,
        help="Python interpreter containing the declared PEP 517 build backend (default: current interpreter).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Verify wheel contents, isolated installation, import behavior, and consumer typing."""

    arguments = _arguments(argv)
    temporary_root = Path(tempfile.gettempdir()).resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="ads-bridge-dist-") as scratch_text:
        scratch = Path(scratch_text).resolve(strict=True)
        if scratch.parent != temporary_root or scratch.is_symlink():
            raise RuntimeError("temporary distribution directory failed boundary validation")

        wheelhouse = scratch / "wheelhouse"
        wheelhouse.mkdir()
        source_tree = _stage_distribution_source(scratch)
        _run(
            [
                arguments.build_python,
                "-m",
                "pip",
                "wheel",
                "--disable-pip-version-check",
                "--no-index",
                "--no-deps",
                "--no-build-isolation",
                "--no-cache-dir",
                "--wheel-dir",
                str(wheelhouse),
                str(source_tree),
            ],
            cwd=scratch,
            environment=_clean_environment(),
        )
        wheels = tuple(wheelhouse.glob("*.whl"))
        if len(wheels) != 1:
            raise RuntimeError(f"expected exactly one wheel, found {len(wheels)}")
        wheel = wheels[0]
        _validate_wheel(wheel)

        venv = scratch / "venv"
        _run([sys.executable, "-m", "venv", str(venv)], cwd=scratch)
        installed_python = _venv_python(venv)
        _run(
            [str(installed_python), "-m", "pip", "install", "--no-deps", "--no-index", str(wheel)],
            cwd=scratch,
            environment=_clean_environment(),
        )
        imported = _run(
            [str(installed_python), "-I", "-W", "error", "-c", _IMPORT_AUDIT],
            cwd=scratch,
            environment=_clean_environment(),
        )
        audit = json.loads(imported.stdout)
        if audit["events"] or audit["before_threads"] != audit["after_threads"]:
            raise RuntimeError(f"installed package import produced side effects: {audit}")

        _run(
            [
                sys.executable,
                "-m",
                "mypy",
                "--config-file",
                str(MYPY_CONFIG),
                "--python-executable",
                str(installed_python),
                str(CONSUMER_FIXTURE),
            ],
            cwd=scratch,
            environment=_clean_environment(),
        )

        print(
            json.dumps(
                {
                    "consumer_mypy": "passed",
                    "import_side_effects": "none",
                    "version": audit["version"],
                    "wheel": wheel.name,
                },
                sort_keys=True,
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
