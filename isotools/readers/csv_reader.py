"""
Reader for delimited text files (.csv, .tsv, .txt).
"""

from pathlib import Path
from typing import Any, List, Optional

import pandas as pd

from .base import BaseReader


class CsvReader(BaseReader):
    """
    Reads IRMS sequence exports from CSV, TSV, or delimited text files.
    """

    def read(
        self,
        source: Any,
        sep: Optional[str] = None,
        exclude_rows: Optional[List[int]] = None,
        **kwargs: Any,
    ) -> pd.DataFrame:
        """
        Reads a CSV/TSV file and normalizes it into the canonical replicate DataFrame.

        Args:
            source: Path to the CSV/TSV file.
            sep: Column delimiter. Defaults to '\\t' for .tsv files and ',' otherwise.
            exclude_rows: Optional list of row IDs to ignore.
        """
        path = Path(str(source))
        delimiter = sep if sep is not None else ("\t" if path.suffix.lower() == ".tsv" else ",")
        try:
            df = pd.read_csv(source, sep=delimiter, **kwargs)
        except Exception as exc:
            raise IOError(f"Failed to read file {source}: {exc}") from exc

        return self._normalize_dataframe(
            df,
            source_label=str(source),
            exclude_rows=exclude_rows,
            require_row=False,
            require_peak_nr=False,
        )
