"""Acceptance tests for the formal M1 package and import boundary."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

import ads_bridge  # noqa: E402


class PackageStructureTests(unittest.TestCase):
    """Verify metadata, public API, typing marker, and side-effect-free import."""

    def test_public_api_is_explicit_and_minimal(self) -> None:
        self.assertEqual(
            ads_bridge.__all__,
            [
                "AdsClient",
                "BridgeError",
                "CapabilityReport",
                "DEFAULT_OPERATION_REGISTRY",
                "DispatcherCapability",
                "ErrorCategory",
                "ErrorLayer",
                "EndpointUnavailableError",
                "ExecutionResult",
                "ExecutionState",
                "ExecutionStatus",
                "HealthReport",
                "HealthState",
                "LocalStatusReport",
                "LocalStatusState",
                "MainThreadDispatcher",
                "OperationHandler",
                "PROTOCOL",
                "OperationRegistry",
                "OperationSpec",
                "ProtocolError",
                "RequestEnvelope",
                "RiskLevel",
                "ResponseProtocolError",
                "__version__",
                "addon_status",
                "classify_error",
                "decode_request",
                "encode_request",
                "encode_result",
                "new_request_id",
                "probe_qt_capability",
                "probe_local_status",
                "start_addon",
                "stop_addon",
            ],
        )
        self.assertEqual(ads_bridge.__version__, "0.1.0.dev0")

    def test_project_metadata_matches_package_and_has_no_runtime_dependencies(self) -> None:
        with (PROJECT_ROOT / "pyproject.toml").open("rb") as stream:
            configuration = tomllib.load(stream)

        project = configuration["project"]
        self.assertEqual(project["name"], "ads-bridge-lite")
        self.assertEqual(project["version"], ads_bridge.__version__)
        self.assertEqual(project["requires-python"], ">=3.11")
        self.assertEqual(project["dependencies"], [])
        self.assertEqual(project["scripts"], {"ads-bridge": "ads_bridge.cli:main"})
        self.assertEqual(configuration["tool"]["setuptools"]["package-dir"], {"": "src"})

    def test_package_contains_only_files_from_completed_m1_tasks(self) -> None:
        package_files = {
            path.relative_to(SOURCE_ROOT / "ads_bridge").as_posix()
            for path in (SOURCE_ROOT / "ads_bridge").iterdir()
            if path.is_file()
        }

        self.assertEqual(
            package_files,
            {
                "__init__.py",
                "_json.py",
                "_request_cache.py",
                "_version.py",
                "addon.py",
                "client.py",
                "cli.py",
                "errors.py",
                "dispatcher.py",
                "operations.py",
                "protocol.py",
                "py.typed",
                "reports.py",
                "results.py",
                "schema.py",
                "status.py",
            },
        )

    def test_fresh_import_has_no_network_process_or_file_write_side_effect(self) -> None:
        audit_script = r"""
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
import ads_bridge
after_threads = threading.active_count()
print(json.dumps({
    "events": events,
    "before_threads": before_threads,
    "after_threads": after_threads,
    "version": ads_bridge.__version__,
}, sort_keys=True))
"""
        environment = os.environ.copy()
        environment["PYTHONPATH"] = str(SOURCE_ROOT)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        completed = subprocess.run(
            [sys.executable, "-W", "error", "-c", audit_script],
            cwd=PROJECT_ROOT,
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="strict",
            timeout=15,
            check=False,
        )

        self.assertEqual(completed.returncode, 0, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertEqual(result["events"], [])
        self.assertEqual(result["before_threads"], result["after_threads"])
        self.assertEqual(result["version"], ads_bridge.__version__)


if __name__ == "__main__":
    unittest.main()
