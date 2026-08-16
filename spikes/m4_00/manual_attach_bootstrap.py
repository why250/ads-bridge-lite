"""Attach the fixed read-only Bridge from one ADS 2025 Interactive Python Console."""

from __future__ import annotations

import json
import sys
from pathlib import Path

RELEASE_ROOT = Path(
    "/home/userone/.local/share/ads-bridge/profiles/default-8cfaacbbf96a/clients/"
    "manual-readonly/releases/sha256-1a4dea4c4515ab93aa4ef990"
)
SOCKET_PATH = "/home/userone/.local/share/ads-bridge/manual/socket/endpoint.sock"

sys.dont_write_bytecode = True
release_text = str(RELEASE_ROOT)
if release_text not in sys.path:
    sys.path.insert(0, release_text)

import ads_bridge as _ads_bridge  # noqa: E402
from ads_bridge import manual_attach_readonly  # noqa: E402

expected_package = (RELEASE_ROOT / "ads_bridge" / "__init__.py").resolve()
loaded_package = Path(_ads_bridge.__file__).resolve()
if loaded_package != expected_package:
    raise RuntimeError("ADS Bridge manual attach refused a different loaded release")

result = manual_attach_readonly(SOCKET_PATH)
print("ADS_BRIDGE_MANUAL_ATTACH_RESULT=" + json.dumps(result, separators=(",", ":"), sort_keys=True))
