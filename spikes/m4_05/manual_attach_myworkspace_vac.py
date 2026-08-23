"""Attach the approved MyWorkspace SRC3.Vac typed endpoint from ADS 2025."""

from __future__ import annotations

import json
import sys
from pathlib import Path

RELEASE_ROOT = Path(
    "/home/userone/.local/share/ads-bridge/profiles/ic_server-4cfede62b1e8/clients/"
    "m4-typed-sdk/releases/sha256-79bba850b387a820fa9b06d5"
)
EXPECTED_BUNDLE_SHA256 = "79bba850b387a820fa9b06d57ff71498d02deadc7a4e60685e8b7a5221094224"
SOCKET_PATH = "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock"

sys.dont_write_bytecode = True
release_text = str(RELEASE_ROOT)
if release_text not in sys.path:
    sys.path.insert(0, release_text)

import ads_bridge as _ads_bridge  # noqa: E402
from ads_bridge.manual_attach import manual_attach_m4_myworkspace_src3_vac  # noqa: E402

expected_package = (RELEASE_ROOT / "ads_bridge" / "__init__.py").resolve()
loaded_package = Path(_ads_bridge.__file__).resolve()
if loaded_package != expected_package:
    raise RuntimeError("ADS Bridge MyWorkspace attach refused a different loaded release; restart ADS before attaching")

result = manual_attach_m4_myworkspace_src3_vac(SOCKET_PATH)
result["bundle_sha256"] = EXPECTED_BUNDLE_SHA256
print("ADS_BRIDGE_M4_MYWORKSPACE_ATTACH_RESULT=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
