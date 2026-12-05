"""
Reader for Thermo Isodat Excel (.xls / .xlsx) exports.
"""

import warnings
from pathlib import Path
from typing import Any, List, Optional, Union

import pandas as pd

from .base import BaseReader


class IsodatReader(BaseReader):
    """
    Handles reading and initial cleaning of Isodat Excel files (.xls / .xlsx).
    """

    def read(
        self,
        source: Any,
        sheet_name: Union[int, str] = 0,
        exclude_rows: Optional[List[int]] = None,
        **kwargs: Any,
    ) -> pd.DataFrame:
        """
        Reads an Isodat Excel file, validates essential columns, and filters rows.

        Args:
            source: Path to the .xls or .xlsx file.
            sheet_name: Sheet index or name.
            exclude_rows: Optional list of row IDs to ignore.
        """
        filepath = str(source) if isinstance(source, Path) else source
        try:
            with warnings.catch_warnings():
                warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
                df = pd.read_excel(filepath, sheet_name=sheet_name, **kwargs)
        except Exception as exc:
            raise IOError(f"Failed to read file {filepath}: {exc}") from exc

        return self._normalize_dataframe(
            df,
            source_label=str(filepath),
            exclude_rows=exclude_rows,
            require_row=True,
            require_peak_nr=True,
        )
