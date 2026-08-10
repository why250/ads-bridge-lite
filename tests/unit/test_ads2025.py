"""Unit tests for the ADS 2025 version-locked window/design adapter."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from ads_bridge.ads2025 import (  # noqa: E402
    Ads2025AdapterError,
    Ads2025DesignAdapter,
    create_ads2025_read_facade,
)
from ads_bridge.facade import AdsReadFacade  # noqa: E402


class _PdeApp:
    def __init__(self, design_impl: object) -> None:
        self.design_impl = design_impl
        self.calls: list[object] = []

    def get_design_from_window(self, window_impl: object) -> object:
        self.calls.append(window_impl)
        return self.design_impl


class _DesignType:
    calls: list[object] = []

    @classmethod
    def _from_impl(cls, design_impl: object) -> object:
        cls.calls.append(design_impl)
        return SimpleNamespace(wrapped=design_impl)


class Ads2025DesignAdapterTests(unittest.TestCase):
    """Verify exact private binding, lazy construction, and stable failures."""

    def setUp(self) -> None:
        _DesignType.calls.clear()

    def test_adapter_uses_exact_window_impl_and_design_wrapper_once(self) -> None:
        raw_design = object()
        pde_app = _PdeApp(raw_design)
        adapter = Ads2025DesignAdapter(pde_app, _DesignType)
        window_impl = object()

        design = adapter(SimpleNamespace(_impl=window_impl))

        self.assertEqual(pde_app.calls, [window_impl])
        self.assertEqual(_DesignType.calls, [raw_design])
        self.assertIs(design.wrapped, raw_design)  # type: ignore[attr-defined]

    def test_missing_or_invalid_adapter_boundaries_fail_closed(self) -> None:
        with self.assertRaises(Ads2025AdapterError):
            Ads2025DesignAdapter(object(), _DesignType)

        adapter = Ads2025DesignAdapter(_PdeApp(object()), _DesignType)
        with self.assertRaises(Ads2025AdapterError):
            adapter(object())

        pde_app = _PdeApp(None)
        with self.assertRaises(Ads2025AdapterError):
            Ads2025DesignAdapter(pde_app, _DesignType)(SimpleNamespace(_impl=object()))

    def test_runtime_factory_imports_only_when_explicitly_called(self) -> None:
        pde_app = _PdeApp(object())
        de_module = SimpleNamespace(db_uu=SimpleNamespace(Design=_DesignType))
        app_module = object()
        modules = {
            "keysight.ads.de": de_module,
            "keysight.ads.de.app": app_module,
            "_pde_app": pde_app,
        }

        with mock.patch("ads_bridge.ads2025.import_module", side_effect=modules.__getitem__) as importer:
            facade = create_ads2025_read_facade()

        self.assertIsInstance(facade, AdsReadFacade)
        self.assertEqual(
            tuple(facade.handlers),
            ("session.inspect", "catalog.list", "schematic.inspect_active", "schematic.inspect"),
        )
        self.assertEqual(
            [call.args[0] for call in importer.call_args_list],
            ["keysight.ads.de", "keysight.ads.de.app", "_pde_app"],
        )


if __name__ == "__main__":
    unittest.main()
