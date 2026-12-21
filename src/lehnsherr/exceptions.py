"""Exception hierarchy."""

from __future__ import annotations


class LehnsherrError(Exception):
    """Base class for every error this package raises."""


class LiveSessionError(LehnsherrError):
    """A live session could not start or continue."""
