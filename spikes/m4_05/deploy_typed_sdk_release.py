"""Deploy the M4 typed SDK package as an isolated immutable release."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.config import load_profile  # noqa: E402
from ads_bridge.deployment import DeploymentManager, build_deployment_bundle  # noqa: E402
from ads_bridge.ssh import SSHRunner  # noqa: E402

CLIENT_ID = "m4-typed-sdk"
PROFILE_NAME = "IC_Server"
PROFILE_ENVIRONMENT = {
    "ADS_BRIDGE_SSH_TARGET_IC_Server": "IC_Server",
    "ADS_BRIDGE_REMOTE_USER_IC_Server": "userone",
    "ADS_BRIDGE_REMOTE_ROOT_IC_Server": "/home/userone/.local/share/ads-bridge",
    "ADS_BRIDGE_REMOTE_SOCKET_IC_Server": "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock",
    "ADS_BRIDGE_LOCAL_PORT_IC_Server": "48766",
}


def main() -> int:
    """Build, deploy, verify, and report one content-addressed M4 release."""

    profile = load_profile(
        PROFILE_NAME,
        environ=PROFILE_ENVIRONMENT,
        cwd=SOURCE_ROOT,
        home=SOURCE_ROOT,
    )
    bundle = build_deployment_bundle(
        profile,
        client_id=CLIENT_ID,
        source_directory=SOURCE_ROOT / "ads_bridge",
    )
    with tempfile.TemporaryDirectory(prefix="m4-") as control_directory:
        runner = SSHRunner.from_profile(profile, control_directory=control_directory)
        result = DeploymentManager(runner).deploy(bundle)
    print(
        json.dumps(
            {
                "schema": "ads-bridge-m4-deployment/1",
                "state": result.state.value,
                "release_root": str(result.release_root),
                "bundle_sha256": result.bundle_sha256,
                "file_count": result.file_count,
            },
            separators=(",", ":"),
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
