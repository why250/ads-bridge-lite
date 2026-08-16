"""Deploy the D0 package as one isolated immutable release on IC_Server."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge import DeploymentManager, SSHRunner, build_deployment_bundle, load_profile  # noqa: E402

CLIENT_ID = "d0-raw-demo"
PROFILE_NAME = "IC_Server"
PROFILE_ENVIRONMENT = {
    "ADS_BRIDGE_SSH_TARGET_IC_Server": "IC_Server",
    "ADS_BRIDGE_REMOTE_USER_IC_Server": "userone",
    "ADS_BRIDGE_REMOTE_ROOT_IC_Server": "/home/userone/.local/share/ads-bridge",
    "ADS_BRIDGE_REMOTE_SOCKET_IC_Server": "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock",
    "ADS_BRIDGE_LOCAL_PORT_IC_Server": "48766",
}


def main() -> int:
    """Build, deploy, fully verify, and report one content-addressed release."""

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
    # Keep the complete OpenSSH ControlPath below the portable 88-byte bound.
    with tempfile.TemporaryDirectory(prefix="d0-") as control_directory:
        runner = SSHRunner.from_profile(profile, control_directory=control_directory)
        result = DeploymentManager(runner).deploy(bundle)
    print(
        json.dumps(
            {
                "schema": "ads-bridge-d0-deployment/1",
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
