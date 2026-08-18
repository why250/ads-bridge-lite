"""Attach the fixed M4 typed SDK Bridge from one ADS 2025 Python Console."""

from __future__ import annotations

import json
import sys
from pathlib import Path

RELEASE_ROOT = Path(
    "/home/userone/.local/share/ads-bridge/profiles/ic_server-4cfede62b1e8/clients/"
    "m4-typed-sdk/releases/sha256-90e61dc262d23a57147f412b"
)
EXPECTED_BUNDLE_SHA256 = "90e61dc262d23a57147f412b4ac7abd159e598f3d5cb05a184718d4c27bd2ada"
SOCKET_PATH = "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock"
WORKSPACE_PATH = "/home/userone/.local/share/ads-bridge/live/m4-06-20260816-a1_wrk"
RECONCILIATION_STATE_FILE = "/home/userone/.local/share/ads-bridge/manual/state/m4-parameter-reconciliation.json"

sys.dont_write_bytecode = True
release_text = str(RELEASE_ROOT)
if release_text not in sys.path:
    sys.path.insert(0, release_text)

import ads_bridge as _ads_bridge  # noqa: E402
from ads_bridge import manual_attach_m4_parameter_fixture  # noqa: E402

expected_package = (RELEASE_ROOT / "ads_bridge" / "__init__.py").resolve()
loaded_package = Path(_ads_bridge.__file__).resolve()
if loaded_package != expected_package:
    raise RuntimeError("ADS Bridge M4 attach refused a different loaded release; restart ADS before attaching")

result = manual_attach_m4_parameter_fixture(
    SOCKET_PATH,
    WORKSPACE_PATH,
    RECONCILIATION_STATE_FILE,
)
result["bundle_sha256"] = EXPECTED_BUNDLE_SHA256
print("ADS_BRIDGE_M4_ATTACH_RESULT=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
