"""ADS 2025 version-locked binding from public windows to read-only designs."""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module
from typing import NoReturn

from ads_bridge.facade import AdsReadFacade


class Ads2025AdapterError(RuntimeError):
    """The ADS 2025 private window/design binding is unavailable or invalid."""


def _attribute(value: object, name: str) -> object:
    return getattr(value, name)


class Ads2025DesignAdapter:
    """Wrap ADS 2025 ``Window._impl`` as a user-unit design without opening it."""

    def __init__(self, pde_app_module: object, design_type: object) -> None:
        """Freeze the two exact ADS 2025 private wrapper callables."""

        try:
            get_design_from_window = _attribute(pde_app_module, "get_design_from_window")
            from_impl = _attribute(design_type, "_from_impl")
        except BaseException as exc:
            raise Ads2025AdapterError("ADS 2025 window/design adapter entry points are unavailable.") from exc
        if not callable(get_design_from_window) or not callable(from_impl):
            raise Ads2025AdapterError("ADS 2025 window/design adapter entry points are invalid.")
        self._get_design_from_window: Callable[[object], object] = get_design_from_window
        self._from_impl: Callable[[object], object] = from_impl

    def __call__(self, window: object) -> object:
        """Return the existing window design through the exact ADS 2025 wrappers."""

        try:
            window_impl = _attribute(window, "_impl")
            if window_impl is None:
                self._invalid()
            design_impl = self._get_design_from_window(window_impl)
            if design_impl is None:
                self._invalid()
            design = self._from_impl(design_impl)
            if design is None:
                self._invalid()
            return design
        except Ads2025AdapterError:
            raise
        except BaseException as exc:
            raise Ads2025AdapterError("ADS 2025 could not resolve an existing window design.") from exc

    @staticmethod
    def _invalid() -> NoReturn:
        raise Ads2025AdapterError("ADS 2025 returned an invalid existing window design.")


def create_ads2025_read_facade() -> AdsReadFacade:
    """Create the fixed read facade lazily inside an ADS 2025 PDE process."""

    try:
        de_module = import_module("keysight.ads.de")
        app_module = import_module("keysight.ads.de.app")
        pde_app_module = import_module("_pde_app")
        db_uu_module = _attribute(de_module, "db_uu")
        design_type = _attribute(db_uu_module, "Design")
        adapter = Ads2025DesignAdapter(pde_app_module, design_type)
        return AdsReadFacade(de_module, app_module, design_from_window=adapter)
    except Ads2025AdapterError:
        raise
    except BaseException as exc:
        raise Ads2025AdapterError("ADS 2025 read facade dependencies are unavailable.") from exc


__all__ = ["Ads2025AdapterError", "Ads2025DesignAdapter", "create_ads2025_read_facade"]
