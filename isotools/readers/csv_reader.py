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
        header: int = 0,
        decimal: str = ".",
        **kwargs: Any,
    ) -> pd.DataFrame:
        """
        Reads a CSV/TSV file and normalizes it into the canonical replicate DataFrame.

        Args:
            source: Path to the CSV/TSV file.
            sep: Column delimiter. Defaults to auto-detection for ';'/','/tab (.tsv -> '\\t').
            exclude_rows: Optional list of row IDs to ignore.
            header: 0-based header row index inside the file.
            decimal: Decimal separator character ('.' or ',').
        """
        path = Path(str(source))
        if sep is not None:
            delimiter = sep
        elif path.suffix.lower() == ".tsv":
            delimiter = "\t"
        else:
            delimiter = ","
            if path.exists():
                try:
                    raw_head = path.read_bytes()[:8192]
                    lines = [ln for ln in raw_head.decode("utf-8", errors="replace").splitlines() if ln.strip()][
                        header : header + 10
                    ]
                    if lines:
                        semis = [ln.count(";") for ln in lines]
                        commas = [ln.count(",") for ln in lines]
                        if max(semis) >= 2 and sum(commas) == 0:
                            delimiter = ";"
                except Exception:
                    pass
        try:
            df = pd.read_csv(source, sep=delimiter, header=header, decimal=decimal, **kwargs)
        except Exception as exc:
            raise IOError(f"Failed to read file {source}: {exc}") from exc

        return self._normalize_dataframe(
            df,
            source_label=str(source),
            exclude_rows=exclude_rows,
            require_row=False,
            require_peak_nr=False,
            decimal=decimal,
        )
