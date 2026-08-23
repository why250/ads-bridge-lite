"""Public package interface for ads-bridge-lite."""

from ads_bridge._version import __version__
from ads_bridge.catalog import CatalogReference
from ads_bridge.paging import SchematicPageRequest
from ads_bridge.sdk import AdsSdk

__all__ = ["AdsSdk", "CatalogReference", "SchematicPageRequest", "__version__"]
