"""
Reader for in-memory pandas DataFrames.
"""

from typing import Any, List, Optional

import pandas as pd

from .base import BaseReader


class DataFrameReader(BaseReader):
    """
    Validates and normalizes an in-memory pandas DataFrame into isotools' canonical schema.
    """

    def read(
        self,
        source: Any,
        exclude_rows: Optional[List[int]] = None,
        source_label: str = "<DataFrame>",
        **kwargs: Any,
    ) -> pd.DataFrame:
        """
        Normalizes an in-memory DataFrame without mutating the caller's object.
        """
        if not isinstance(source, pd.DataFrame):
            raise TypeError(f"DataFrameReader expected a pandas.DataFrame, got {type(source).__name__}.")

        return self._normalize_dataframe(
            source,
            source_label=source_label,
            exclude_rows=exclude_rows,
            require_row=False,
            require_peak_nr=False,
        )
