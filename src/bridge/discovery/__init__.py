"""Provider and model discovery for the API-less G4F backend."""

from .registry import DiscoveryReport, discover

__all__ = ["DiscoveryReport", "discover"]
