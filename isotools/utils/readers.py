"""
Deprecated compatibility shim for isotools.readers.IsodatReader.
"""

import warnings
from typing import Any

import pandas as pd  # noqa: F401 - preserved for v0.x mock-patch compatibility

from ..readers.isodat import IsodatReader as _IsodatReader


def __getattr__(name: str) -> Any:
    """Provides v0.x deprecated access to IsodatReader from isotools.utils.readers."""
    if name == "IsodatReader":
        warnings.warn(
            "Importing IsodatReader from isotools.utils.readers is deprecated and will be "
            "removed in v1.0. Import IsodatReader from isotools.readers or isotools instead.",
            DeprecationWarning,
            stacklevel=2,
        )
        return _IsodatReader
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
