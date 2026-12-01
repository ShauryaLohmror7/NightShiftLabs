"""In-memory fault injection for one action in a local stress-test run."""

from .adapter import OBSERVATION_UNAVAILABLE, SERVICE_UNAVAILABLE, FaultAdapter, LocalOperation

__all__ = ["OBSERVATION_UNAVAILABLE", "SERVICE_UNAVAILABLE", "FaultAdapter", "LocalOperation"]
