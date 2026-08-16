"""Attach the fixed R0 raw-script Bridge from one ADS 2025 Python Console."""

from __future__ import annotations

import json
import sys
from pathlib import Path

RELEASE_ROOT = Path(
    "/home/userone/.local/share/ads-bridge/profiles/ic_server-4cfede62b1e8/clients/"
    "r0-raw-script/releases/sha256-e390dc33ad7d39375b7d47b8"
)
EXPECTED_BUNDLE_SHA256 = "e390dc33ad7d39375b7d47b8aa7c52b5dc9f8138f15fc4ae6286a91ba43f4de5"
SOCKET_PATH = "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock"

sys.dont_write_bytecode = True
release_text = str(RELEASE_ROOT)
if release_text not in sys.path:
    sys.path.insert(0, release_text)

import ads_bridge as _ads_bridge  # noqa: E402
from ads_bridge import manual_attach_raw_demo  # noqa: E402

expected_package = (RELEASE_ROOT / "ads_bridge" / "__init__.py").resolve()
loaded_package = Path(_ads_bridge.__file__).resolve()
if loaded_package != expected_package:
    raise RuntimeError("ADS Bridge R0 attach refused a different loaded release; restart ADS before attaching")

result = manual_attach_raw_demo(SOCKET_PATH)
result["bundle_sha256"] = EXPECTED_BUNDLE_SHA256
print("ADS_BRIDGE_R0_ATTACH_RESULT=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
