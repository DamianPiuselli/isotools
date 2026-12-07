"""
Long-term laboratory QA/QC tracking and Shewhart control chart generation.
"""

import html
import os
import warnings
from datetime import datetime
from typing import List, Optional, Tuple

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.io as pio
from plotly.offline import get_plotlyjs


class QualityControlLog:
    """
    Manages a persistent CSV log of quality control standard measurements and
    analytical run parameters across batches, supporting ISO/IEC 17025 longitudinal
    monitoring and Shewhart control chart visualization.
    """

    COLUMNS = [
        "timestamp",
        "filename",
        "acquisition_date",
        "system_name",
        "target_column",
        "scale",
        "standard_name",
        "true_value",
        "u_true",
        "measured_value",
        "combined_uncertainty",
        "bias",
        "en_score",
        "within_unc",
        "strategy_name",
        "cal_slope",
        "cal_intercept",
        "blank_mean_area",
        "blank_mean_delta",
        "linearity_slope",
        "drift_slope",
    ]

    def __init__(self, filepath: str):
        self.filepath = filepath

    def load(self) -> pd.DataFrame:
        """Loads the historical QA/QC log from disk, or returns an empty DataFrame."""
        if not os.path.exists(self.filepath):
            return pd.DataFrame(columns=self.COLUMNS)
        return pd.read_csv(self.filepath)

    @staticmethod
    def _batch_row_key(row: pd.Series) -> tuple:
        """Builds a deduplication key for a QC log row."""
        return (
            str(row.get("filename", "")).strip(),
            str(row.get("acquisition_date", "")).strip(),
            str(row.get("target_column", "")).strip().lower(),
            str(row.get("standard_name", "")).strip().lower(),
        )

    def record_batch(self, batch, allow_duplicates: bool = False) -> pd.DataFrame:
        """
        Extracts control standard performance and batch calibration metadata from a
        processed Batch object and appends them to the persistent CSV log.

        Args:
            batch: A processed Batch instance with control standards.
            allow_duplicates: If False (default), skips entries matching an existing
                (filename, acquisition_date, target_column, standard_name) key.

        Returns:
            DataFrame of newly appended rows.
        """
        if batch.summary is None:
            raise RuntimeError("Cannot record an unprocessed batch. Call batch.process() first.")

        if hasattr(batch, "get_qaqc"):
            qaqc_df = batch.get_qaqc(round_decimals=None)
        else:
            qaqc_df = batch.qaqc
        if qaqc_df.empty:
            return pd.DataFrame(columns=self.COLUMNS)

        target_col = batch.config.target_column
        corr_col = f"corrected_{target_col}"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        strategy_name = type(batch.strategy).__name__ if batch.strategy else None
        cal_slope = getattr(batch.strategy, "slope", np.nan)
        cal_intercept = getattr(batch.strategy, "intercept", np.nan)
        blank_area = batch.blank_info.get("mean_area", np.nan) if batch.blank_info else np.nan
        blank_delta = batch.blank_info.get("mean_delta", np.nan) if batch.blank_info else np.nan
        lin_slope = batch.linearity_info.get("slope", np.nan) if batch.linearity_info else np.nan
        drift_slope = batch.drift_info.get("slope", np.nan) if batch.drift_info else np.nan

        new_rows = []
        for std_name, row in qaqc_df.iterrows():
            new_rows.append(
                {
                    "timestamp": now_str,
                    "filename": batch.filename,
                    "acquisition_date": batch.acquisition_date,
                    "system_name": batch.config.name,
                    "target_column": target_col,
                    "scale": batch.config.scale,
                    "standard_name": str(std_name),
                    "true_value": float(row["True_Value"]),
                    "u_true": float(row.get("u_True", 0.0)),
                    "measured_value": float(row[corr_col]),
                    "combined_uncertainty": float(row["combined_uncertainty"]),
                    "bias": float(row["Bias"]),
                    "en_score": float(row.get("En_Score", np.nan)),
                    "within_unc": bool(row["Within_Unc"]),
                    "strategy_name": strategy_name,
                    "cal_slope": float(cal_slope) if cal_slope is not None else np.nan,
                    "cal_intercept": (float(cal_intercept) if cal_intercept is not None else np.nan),
                    "blank_mean_area": float(blank_area),
                    "blank_mean_delta": float(blank_delta),
                    "linearity_slope": float(lin_slope),
                    "drift_slope": float(drift_slope),
                }
            )

        new_df = pd.DataFrame(new_rows, columns=self.COLUMNS)
        parent_dir = os.path.dirname(os.path.abspath(self.filepath))
        if parent_dir and not os.path.exists(parent_dir):
            os.makedirs(parent_dir, exist_ok=True)

        if os.path.exists(self.filepath) and os.path.getsize(self.filepath) > 0:
            existing_df = self.load()
            if not allow_duplicates and not existing_df.empty:
                existing_keys = {self._batch_row_key(r) for _, r in existing_df.iterrows()}
                keep_mask = [self._batch_row_key(r) not in existing_keys for _, r in new_df.iterrows()]
                skipped = len(new_df) - sum(keep_mask)
                if skipped:
                    warnings.warn(
                        f"Skipped {skipped} duplicate QA/QC log row(s) already recorded for "
                        f"'{batch.filename}' ({batch.acquisition_date}).",
                        stacklevel=2,
                    )
                new_df = new_df.loc[keep_mask].reset_index(drop=True)
                if new_df.empty:
                    return new_df

            if list(existing_df.columns) != self.COLUMNS:
                unified_cols = list(self.COLUMNS) + [c for c in existing_df.columns if c not in self.COLUMNS]
                combined = pd.concat(
                    [existing_df.reindex(columns=unified_cols), new_df.reindex(columns=unified_cols)],
                    ignore_index=True,
                )
                combined.to_csv(self.filepath, mode="w", header=True, index=False)
                return new_df

            new_df.to_csv(self.filepath, mode="a", header=False, index=False)
            return new_df

        new_df.to_csv(self.filepath, mode="w", header=True, index=False)
        return new_df

    def get_control_history(self, standard_name: str, target_column: Optional[str] = None) -> pd.DataFrame:
        """
        Returns the historical QA/QC log entries matching `standard_name`
        (and optionally `target_column`), sorted chronologically by acquisition_date.
        """
        df = self.load()
        if df.empty:
            return df

        mask = df["standard_name"].astype(str).str.strip().str.lower() == standard_name.strip().lower()
        if target_column:
            mask = mask & (df["target_column"].astype(str).str.strip().str.lower() == target_column.strip().lower())
        hist = df[mask].copy()
        if hist.empty:
            return hist.reset_index(drop=True)

        acq_dt = pd.to_datetime(hist["acquisition_date"], errors="coerce")
        ts_dt = (
            pd.to_datetime(hist["timestamp"], errors="coerce")
            if "timestamp" in hist.columns
            else pd.Series(pd.NaT, index=hist.index)
        )
        hist["_sort_dt"] = acq_dt.fillna(ts_dt)
        hist = hist.sort_values(
            by=["_sort_dt", "timestamp"] if "timestamp" in hist.columns else ["_sort_dt"],
            kind="mergesort",
            na_position="last",
        ).drop(columns=["_sort_dt"])
        return hist.reset_index(drop=True)

    def plot_shewhart(
        self,
        standard_name: str,
        target_column: Optional[str] = None,
        ax: Optional[plt.Axes] = None,
    ) -> plt.Axes:
        """
        Plots a Shewhart quality control chart for `standard_name`, displaying:
        - Individual batch measurements with 1-sigma combined uncertainty error bars
        - Certified reference value (dashed green line)
        - Long-term laboratory mean X_bar (solid blue line)
        - Warning limits X_bar +/- 2s (dotted orange lines)
        - Action / control limits X_bar +/- 3s (dashed red lines)
        """
        hist = self.get_control_history(standard_name, target_column=target_column)
        if hist.empty:
            raise ValueError(f"No historical QA/QC records found for '{standard_name}'.")

        if ax is None:
            _, ax = plt.subplots(figsize=(10, 5))

        x_idx = np.arange(1, len(hist) + 1)
        y_vals = hist["measured_value"].values.astype(float)
        y_errs = hist["combined_uncertainty"].values.astype(float)
        true_val = float(hist["true_value"].iloc[-1])

        mean_val = float(np.mean(y_vals))
        sd_val = float(np.std(y_vals, ddof=1)) if len(y_vals) > 1 else 0.0

        ax.errorbar(
            x_idx,
            y_vals,
            yerr=y_errs,
            fmt="o-",
            color="#1f77b4",
            ecolor="#7f7f7f",
            capsize=4,
            label="Measured ± u_c",
            zorder=4,
        )
        ax.axhline(
            true_val,
            color="#2ca02c",
            linestyle="--",
            linewidth=1.5,
            label=f"Certified ({true_val:.2f} ‰)",
        )
        ax.axhline(
            mean_val,
            color="#1f77b4",
            linestyle="-",
            linewidth=1.2,
            label=f"Lab Mean ({mean_val:.2f} ‰)",
        )

        if sd_val > 0:
            ax.axhline(
                mean_val + 2 * sd_val,
                color="#ff7f0e",
                linestyle=":",
                label=f"±2s Warning (±{2 * sd_val:.2f} ‰)",
            )
            ax.axhline(mean_val - 2 * sd_val, color="#ff7f0e", linestyle=":")
            ax.axhline(
                mean_val + 3 * sd_val,
                color="#d62728",
                linestyle="--",
                label=f"±3s Action (±{3 * sd_val:.2f} ‰)",
            )
            ax.axhline(mean_val - 3 * sd_val, color="#d62728", linestyle="--")

        scale_str = str(hist["scale"].iloc[-1]) if "scale" in hist.columns else ""
        t_col = str(hist["target_column"].iloc[-1])
        unit_label = f"‰ vs. {scale_str}" if scale_str and scale_str != "nan" else "‰"

        ax.set_title(
            f"Shewhart Control Chart: {standard_name} ({t_col})",
            fontsize=12,
            fontweight="bold",
        )
        ax.set_xlabel("Analytical Run Sequence", fontsize=10)
        ax.set_ylabel(f"{t_col} ({unit_label})", fontsize=10)
        ax.set_xticks(x_idx)
        ax.grid(True, linestyle=":", alpha=0.6)
        ax.legend(loc="best", fontsize=9)
        return ax

    def save_shewhart_html(  # pylint: disable=too-many-locals
        self,
        standard_name: str,
        filepath: str,
        target_column: Optional[str] = None,
        offline: bool = False,
    ):
        """
        Generates a standalone interactive Plotly HTML Shewhart control chart report
        for `standard_name`.
        """
        hist = self.get_control_history(standard_name, target_column=target_column)
        if hist.empty:
            raise ValueError(f"No historical QA/QC records found for '{standard_name}'.")

        x_labels = [f"#{i + 1}: {row['filename']} ({row['acquisition_date']})" for i, row in hist.iterrows()]
        y_vals = hist["measured_value"].values.astype(float)
        y_errs = hist["combined_uncertainty"].values.astype(float)
        true_val = float(hist["true_value"].iloc[-1])

        mean_val = float(np.mean(y_vals))
        sd_val = float(np.std(y_vals, ddof=1)) if len(y_vals) > 1 else 0.0

        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=x_labels,
                y=y_vals.tolist(),
                error_y=dict(type="data", array=y_errs.tolist(), visible=True),
                mode="lines+markers",
                name="Measured ± u_c",
                marker=dict(size=9, color="#2563eb"),
                line=dict(color="#2563eb", width=2),
            )
        )

        fig.add_hline(
            y=true_val,
            line_dash="dash",
            line_color="#16a34a",
            annotation_text=f"Certified ({true_val:.2f} ‰)",
            annotation_position="top left",
        )
        fig.add_hline(
            y=mean_val,
            line_dash="solid",
            line_color="#1e40af",
            annotation_text=f"Lab Mean ({mean_val:.2f} ‰)",
            annotation_position="bottom left",
        )

        if sd_val > 0:
            for mult, color, label in [
                (2.0, "#d97706", "+2s Warning"),
                (-2.0, "#d97706", "-2s Warning"),
                (3.0, "#dc2626", "+3s Action"),
                (-3.0, "#dc2626", "-3s Action"),
            ]:
                fig.add_hline(
                    y=mean_val + mult * sd_val,
                    line_dash="dot" if abs(mult) == 2.0 else "dashdot",
                    line_color=color,
                    annotation_text=f"{label} ({mean_val + mult * sd_val:.2f} ‰)",
                )

        scale_str = str(hist["scale"].iloc[-1]) if "scale" in hist.columns else ""
        t_col = str(hist["target_column"].iloc[-1])
        unit_label = f"‰ vs. {scale_str}" if scale_str and scale_str != "nan" else "‰"

        fig.update_layout(
            title=f"Shewhart Control Chart — {standard_name} ({t_col})",
            xaxis_title="Analytical Run",
            yaxis_title=f"{t_col} ({unit_label})",
            template="plotly_white",
            height=520,
        )

        plot_div = pio.to_html(
            fig,
            full_html=False,
            include_plotlyjs=False if offline else "cdn",
        )
        plotly_js = get_plotlyjs().replace("</", "<\\/") if offline else ""
        plotly_script = f"<script>{plotly_js}</script>" if offline else ""
        table_html = hist.to_html(classes="table", border=0, index=False)
        safe_std = html.escape(str(standard_name))
        safe_tcol = html.escape(t_col)
        safe_unit = html.escape(unit_label)

        html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Shewhart Control Chart - {safe_std}</title>
    {plotly_script}
    <style>
        body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem; color: #1e293b; }}
        h1, h2 {{ color: #0f172a; }}
        .summary {{
            margin-bottom: 1.5rem; padding: 1rem; background: #f8fafc;
            border: 1px solid #e2e8f0; border-radius: 6px;
        }}
        table.table {{ border-collapse: collapse; width: 100%; font-size: 0.875rem; margin-top: 1rem; }}
        table.table th, table.table td {{ border: 1px solid #cbd5e1; padding: 0.5rem 0.75rem; text-align: left; }}
        table.table th {{ background: #f1f5f9; }}
    </style>
</head>
<body>
    <h1>Long-Term QA/QC Shewhart Control Chart: {safe_std}</h1>
    <div class="summary">
        <strong>Target Parameter:</strong> {safe_tcol} ({safe_unit}) &nbsp;|&nbsp;
        <strong>Runs Logged:</strong> {len(hist)} &nbsp;|&nbsp;
        <strong>Certified Value:</strong> {true_val:.2f} ‰ &nbsp;|&nbsp;
        <strong>Lab Mean:</strong> {mean_val:.2f} ‰ &nbsp;|&nbsp;
        <strong>Long-Term 1s Repeatability:</strong> {sd_val:.2f} ‰
    </div>
    <div>{plot_div}</div>
    <h2>Historical QA/QC Log</h2>
    <div>{table_html}</div>
</body>
</html>
"""
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(html_doc)

    def _resolve_z_scores(
        self,
        standard_name: str,
        target_column: Optional[str] = None,
        target_value: Optional[float] = None,
        target_sd: Optional[float] = None,
    ) -> Tuple[pd.DataFrame, np.ndarray, float, float]:
        """Loads chronological control history and computes standardized z-scores."""
        hist = self.get_control_history(standard_name, target_column=target_column)
        if hist.empty:
            raise ValueError(f"No historical QA/QC records found for '{standard_name}'.")

        vals = hist["measured_value"].to_numpy(dtype=float)
        finite_vals = vals[np.isfinite(vals)]
        ref_mean = (
            float(target_value)
            if target_value is not None
            else (float(np.mean(finite_vals)) if finite_vals.size > 0 else float("nan"))
        )
        if target_sd is not None:
            ref_sd = float(target_sd)
            if ref_sd <= 0.0:
                raise ValueError(f"target_sd must be positive (got {target_sd}).")
        else:
            ref_sd = float(np.std(finite_vals, ddof=1)) if finite_vals.size > 1 else 0.0

        if ref_sd > 0.0 and np.isfinite(ref_mean):
            z_scores = (vals - ref_mean) / ref_sd
        else:
            z_scores = np.where(np.isfinite(vals), 0.0, np.nan)
        return hist, z_scores, ref_mean, ref_sd

    def evaluate_westgard_rules(
        self,
        standard_name: str,
        target_column: Optional[str] = None,
        target_value: Optional[float] = None,
        target_sd: Optional[float] = None,
    ) -> pd.DataFrame:
        """
        Evaluates Westgard / Nelson multi-rule Shewhart criteria (`1_2s`, `1_3s`,
        `2_2s`, `R_4s`, `4_1s`, `7_x`) across chronological control runs for `standard_name`.
        """
        hist, z, _, _ = self._resolve_z_scores(
            standard_name,
            target_column=target_column,
            target_value=target_value,
            target_sd=target_sd,
        )

        rules_per_row: List[List[str]] = []
        statuses: List[str] = []

        for i in range(len(z)):
            triggered: List[str] = []
            zi = float(z[i])
            if np.isnan(zi):
                rules_per_row.append(triggered)
                statuses.append("MISSING")
                continue

            if abs(zi) > 2.0:
                triggered.append("1_2s")
            if abs(zi) > 3.0:
                triggered.append("1_3s")
            if i >= 1 and np.isfinite(z[i - 1]):
                z_prev = float(z[i - 1])
                if (zi > 2.0 and z_prev > 2.0) or (zi < -2.0 and z_prev < -2.0):
                    triggered.append("2_2s")
                if (zi * z_prev < 0.0) and abs(zi - z_prev) > 4.0:
                    triggered.append("R_4s")
            if i >= 3:
                w4 = z[i - 3 : i + 1]
                if bool(np.all(np.isfinite(w4))) and (bool(np.all(w4 > 1.0)) or bool(np.all(w4 < -1.0))):
                    triggered.append("4_1s")
            if i >= 6:
                w7 = z[i - 6 : i + 1]
                if bool(np.all(np.isfinite(w7))) and (bool(np.all(w7 > 0.0)) or bool(np.all(w7 < 0.0))):
                    triggered.append("7_x")

            reject_rules = [r for r in triggered if r != "1_2s"]
            if reject_rules:
                status = "REJECT"
            elif triggered:
                status = "WARNING"
            else:
                status = "OK"

            rules_per_row.append(triggered)
            statuses.append(status)

        out = pd.DataFrame(
            {
                "acquisition_date": hist["acquisition_date"] if "acquisition_date" in hist.columns else "",
                "filename": hist["filename"] if "filename" in hist.columns else "",
                "measured_value": hist["measured_value"].to_numpy(dtype=float),
                "z_score": z,
                "rules_triggered": rules_per_row,
                "status": statuses,
                "is_out_of_control": [s == "REJECT" for s in statuses],
            }
        )
        return out

    def compute_cusum(
        self,
        standard_name: str,
        target_column: Optional[str] = None,
        target_value: Optional[float] = None,
        target_sd: Optional[float] = None,
        k_slack: float = 0.5,
        h_limit: float = 5.0,
    ) -> pd.DataFrame:
        """
        Computes tabular standardized CUSUM (`C+`, `C-`) for detecting sustained shifts
        in chronological QC records.
        """
        if k_slack < 0.0:
            raise ValueError(f"k_slack cannot be negative (got {k_slack}).")
        if h_limit <= 0.0:
            raise ValueError(f"h_limit must be positive (got {h_limit}).")

        hist, z, _, _ = self._resolve_z_scores(
            standard_name,
            target_column=target_column,
            target_value=target_value,
            target_sd=target_sd,
        )

        c_pos = np.zeros(len(z), dtype=float)
        c_neg = np.zeros(len(z), dtype=float)
        prev_pos = 0.0
        prev_neg = 0.0
        for i, zi in enumerate(z):
            if np.isnan(zi):
                c_pos[i] = np.nan
                c_neg[i] = np.nan
                continue
            prev_pos = max(0.0, prev_pos + float(zi) - k_slack)
            prev_neg = min(0.0, prev_neg + float(zi) + k_slack)
            c_pos[i] = prev_pos
            c_neg[i] = prev_neg

        return pd.DataFrame(
            {
                "acquisition_date": hist["acquisition_date"] if "acquisition_date" in hist.columns else "",
                "filename": hist["filename"] if "filename" in hist.columns else "",
                "measured_value": hist["measured_value"].to_numpy(dtype=float),
                "z_score": z,
                "cusum_pos": c_pos,
                "cusum_neg": c_neg,
                "out_of_control": np.where(np.isfinite(c_pos), (c_pos > h_limit) | (c_neg < -h_limit), False),
            }
        )

    def plot_cusum(
        self,
        standard_name: str,
        target_column: Optional[str] = None,
        target_value: Optional[float] = None,
        target_sd: Optional[float] = None,
        k_slack: float = 0.5,
        h_limit: float = 5.0,
        ax: Optional[plt.Axes] = None,
    ) -> plt.Axes:
        """Plots a tabular standardized CUSUM control chart for `standard_name`."""
        cusum_df = self.compute_cusum(
            standard_name,
            target_column=target_column,
            target_value=target_value,
            target_sd=target_sd,
            k_slack=k_slack,
            h_limit=h_limit,
        )
        if ax is None:
            _, ax = plt.subplots(figsize=(10, 5))

        x_idx = np.arange(1, len(cusum_df) + 1)
        ax.plot(x_idx, cusum_df["cusum_pos"], "o-", color="#2563eb", label="CUSUM C+")
        ax.plot(x_idx, cusum_df["cusum_neg"], "s-", color="#7c3aed", label="CUSUM C-")
        ax.axhline(0.0, color="#64748b", linestyle="-", linewidth=1.0)
        ax.axhline(h_limit, color="#dc2626", linestyle="--", label=f"+h Limit (+{h_limit:.1f})")
        ax.axhline(-h_limit, color="#dc2626", linestyle="--", label=f"-h Limit (-{h_limit:.1f})")

        ax.set_title(f"Tabular CUSUM Chart: {standard_name}", fontsize=12, fontweight="bold")
        ax.set_xlabel("Analytical Run Sequence", fontsize=10)
        ax.set_ylabel("Standardized CUSUM (z-units)", fontsize=10)
        ax.set_xticks(x_idx)
        ax.grid(True, linestyle=":", alpha=0.6)
        ax.legend(loc="best", fontsize=9)
        return ax

    def save_cusum_html(
        self,
        standard_name: str,
        filepath: str,
        target_column: Optional[str] = None,
        target_value: Optional[float] = None,
        target_sd: Optional[float] = None,
        k_slack: float = 0.5,
        h_limit: float = 5.0,
        offline: bool = False,
    ) -> None:
        """Generates a standalone interactive Plotly HTML CUSUM control chart report."""
        cusum_df = self.compute_cusum(
            standard_name,
            target_column=target_column,
            target_value=target_value,
            target_sd=target_sd,
            k_slack=k_slack,
            h_limit=h_limit,
        )
        x_labels = [f"#{i + 1}: {row['filename']} ({row['acquisition_date']})" for i, row in cusum_df.iterrows()]
        fig = go.Figure()
        fig.add_trace(
            go.Scatter(
                x=x_labels,
                y=cusum_df["cusum_pos"].tolist(),
                mode="lines+markers",
                name="CUSUM C+",
                line=dict(color="#2563eb", width=2),
            )
        )
        fig.add_trace(
            go.Scatter(
                x=x_labels,
                y=cusum_df["cusum_neg"].tolist(),
                mode="lines+markers",
                name="CUSUM C-",
                line=dict(color="#7c3aed", width=2),
            )
        )
        fig.add_hline(y=h_limit, line_dash="dash", line_color="#dc2626", annotation_text=f"+h ({h_limit:.1f})")
        fig.add_hline(y=-h_limit, line_dash="dash", line_color="#dc2626", annotation_text=f"-h (-{h_limit:.1f})")
        fig.add_hline(y=0.0, line_dash="solid", line_color="#64748b")
        fig.update_layout(
            title=f"Tabular CUSUM Chart — {standard_name}",
            xaxis_title="Analytical Run",
            yaxis_title="Standardized CUSUM",
            template="plotly_white",
            height=480,
        )

        plot_div = pio.to_html(
            fig,
            full_html=False,
            include_plotlyjs=False if offline else "cdn",
        )
        plotly_js = get_plotlyjs().replace("</", "<\\/") if offline else ""
        plotly_script = f"<script>{plotly_js}</script>" if offline else ""
        table_html = cusum_df.to_html(classes="table", border=0, index=False)
        safe_std = html.escape(str(standard_name))
        n_ooc = int(cusum_df["out_of_control"].sum())

        html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>CUSUM Control Chart - {safe_std}</title>
    {plotly_script}
    <style>
        body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem; color: #1e293b; }}
        h1, h2 {{ color: #0f172a; }}
        .summary {{
            margin-bottom: 1.5rem; padding: 1rem; background: #f8fafc;
            border: 1px solid #e2e8f0; border-radius: 6px;
        }}
        table.table {{ border-collapse: collapse; width: 100%; font-size: 0.875rem; margin-top: 1rem; }}
        table.table th, table.table td {{ border: 1px solid #cbd5e1; padding: 0.5rem 0.75rem; text-align: left; }}
        table.table th {{ background: #f1f5f9; }}
    </style>
</head>
<body>
    <h1>Tabular CUSUM Control Chart: {safe_std}</h1>
    <div class="summary">
        <strong>Runs Logged:</strong> {len(cusum_df)} &nbsp;|&nbsp;
        <strong>Parameters:</strong> k = {k_slack:.2f}, h = {h_limit:.2f} &nbsp;|&nbsp;
        <strong>Out-of-Control Points:</strong> {n_ooc}
    </div>
    <div>{plot_div}</div>
    <h2>CUSUM Values</h2>
    <div>{table_html}</div>
</body>
</html>
"""
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(html_doc)
