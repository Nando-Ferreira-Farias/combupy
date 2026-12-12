"""combupy: a temporal, multi-source entity registry on PostgreSQL."""

from combupy.query import as_of
from combupy.registry import setup

__all__ = ["as_of", "setup"]
