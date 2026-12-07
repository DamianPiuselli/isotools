"""
Matplotlib diagnostic plotting helpers for isotools Batch objects.
"""

from typing import Optional

import matplotlib.pyplot as plt
import numpy as np
import seaborn as sns

from .pipeline.drift import BracketingDriftStage, QuadraticDriftStage


def plot_batch_drift(batch, ax: Optional[plt.Axes] = None, use_working: bool = False) -> plt.Axes:
    """
    Plots target column vs row for all drift monitors with OLS trendlines.
    """
    if not batch.drift_monitors:
        raise ValueError("No drift monitors set. Use set_drift_monitors() first.")

    valid_data = batch.replicates[~batch.replicates["excluded"]].copy()
    valid_data["canonical_name"] = valid_data["sample_name"].apply(
        lambda x: batch.get_canonical_name(x, batch.drift_monitors)
    )
    drift_data = valid_data[valid_data["canonical_name"].notna()]

    if drift_data.empty:
        raise ValueError("No data found matching the registered drift monitors.")

    if ax is None:
        _, ax = plt.subplots(figsize=(10, 6))

    col_to_use = "working_value" if use_working else batch.get_pre_drift_column()

    sns.scatterplot(
        data=drift_data,
        x="row",
        y=col_to_use,
        hue="canonical_name",
        s=60,
        alpha=0.7,
        ax=ax,
        zorder=3,
    )

    drift_stage = batch.stages.get("drift") if (not use_working and hasattr(batch, "stages")) else None
    if isinstance(drift_stage, QuadraticDriftStage):
        x_q = np.linspace(float(drift_data["row"].min()), float(drift_data["row"].max()), 100)
        dr = x_q - drift_stage.r_ref
        y_q = drift_stage.c0 + drift_stage.c1 * dr + drift_stage.c2 * (dr**2)
        ax.plot(x_q, y_q, linestyle="--", alpha=0.8, zorder=2, color="black")
        mon_name = drift_stage.resolved_monitor or drift_stage.monitor_name
        txt = (
            f"{mon_name} (Quadratic):\n"
            f"  y = {drift_stage.c0:.3f} + {drift_stage.c1:.4f}(r - {drift_stage.r_ref:.1f})\n"
            f"      + {drift_stage.c2:.5f}(r - {drift_stage.r_ref:.1f})²\n"
            f"  R² = {drift_stage.r_squared:.3f}"
        )
        ax.annotate(
            txt,
            xy=(0.02, 0.95),
            xycoords="axes fraction",
            fontsize=9,
            bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="black", alpha=0.8),
            verticalalignment="top",
        )
    elif isinstance(drift_stage, BracketingDriftStage) and len(drift_stage.block_rows) >= 2:
        ax.plot(
            drift_stage.block_rows,
            drift_stage.block_means,
            linestyle="--",
            marker="D",
            alpha=0.8,
            zorder=2,
            color="black",
        )
        mon_name = drift_stage.resolved_monitor or drift_stage.monitor_name
        txt = f"{mon_name}:\n  Piecewise Bracketing ({len(drift_stage.block_rows)} blocks)"
        ax.annotate(
            txt,
            xy=(0.02, 0.95),
            xycoords="axes fraction",
            fontsize=9,
            bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="black", alpha=0.8),
            verticalalignment="top",
        )
    else:
        stats_df = batch.check_drift(use_working=use_working)
        for i, (name, row) in enumerate(stats_df.iterrows()):
            group = drift_data[drift_data["canonical_name"] == name]
            x = group["row"]
            y = group[col_to_use]

            slope = row["Slope"]
            intercept = y.mean() - slope * x.mean()
            x_range = np.array([x.min(), x.max()])
            y_range = slope * x_range + intercept

            ax.plot(x_range, y_range, linestyle="--", alpha=0.8, zorder=2, color="black")

            txt = (
                f"{name}:\n\n"
                f"  y = {slope:.3f}x + {intercept:.3f}\n"
                f"  Slope CI 95%: {slope:.3f} ± {row['CI_95']:.3f}\n"
                f"  R² = {row['R_squared']:.3f}, p = {row['p_value']:.3f}"
            )

            ax.annotate(
                txt,
                xy=(0.02, 0.95 - i * 0.15),
                xycoords="axes fraction",
                fontsize=9,
                bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="black", alpha=0.8),
                verticalalignment="top",
            )

    ax.set_title(f"Analytical Drift: {batch.config.name}", fontsize=12, fontweight="bold")
    ax.set_xlabel("Injection (Row)", fontsize=10)
    ax.set_ylabel(
        f"{'Working' if use_working else 'Pre-Drift'} {batch.config.target_column}",
        fontsize=10,
    )
    ax.grid(True, linestyle=":", alpha=0.6)
    ax.legend(title="Drift Monitor", loc="lower right")

    return ax


def plot_batch_calibration(batch, ax: Optional[plt.Axes] = None) -> plt.Axes:
    """
    Plots the calibration curve showing all individual anchor replicates
    and the fitted calibration line.
    """
    if batch.strategy is None:
        raise RuntimeError("Run .process() before requesting calibration plot.")

    valid_data = batch.replicates[~batch.replicates["excluded"]].copy()
    valid_data["canonical_name"] = valid_data["sample_name"].apply(lambda x: batch.get_canonical_name(x, batch.anchors))
    anchor_data = valid_data[valid_data["canonical_name"].notna()].copy()
    anchor_data["d_true"] = anchor_data["canonical_name"].apply(
        lambda canonical_name: batch.anchors[canonical_name].d_true
    )

    if anchor_data.empty:
        raise ValueError("No anchors found in data to plot.")

    if ax is None:
        _, ax = plt.subplots(figsize=(8, 6))

    sns.scatterplot(
        data=anchor_data,
        x="d_true",
        y="working_value",
        hue="canonical_name",
        ax=ax,
        s=60,
        alpha=0.8,
        zorder=3,
    )

    t_min, t_max = anchor_data["d_true"].min(), anchor_data["d_true"].max()
    pad = (t_max - t_min) * 0.1 if t_max != t_min else 1.0
    t_line = np.linspace(t_min - pad, t_max + pad, 100)

    m = batch.strategy.slope
    b = batch.strategy.intercept
    y_line = (t_line * m) + b

    ax.plot(
        t_line,
        y_line,
        color="black",
        linestyle="--",
        label="Calibration Line",
        zorder=2,
    )

    txt = f"Fit Equation (Measured vs True):\n  y = {m:.4f}x + {b:.4f}\n  R² = {batch.strategy.r_squared:.4f}"

    ax.annotate(
        txt,
        xy=(0.05, 0.95),
        xycoords="axes fraction",
        fontsize=10,
        bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="black", alpha=0.8),
        verticalalignment="top",
    )

    scale_suffix = f" vs. {batch.config.scale}" if batch.config.scale else ""
    ax.set_title(f"Calibration Curve: {batch.config.name}", fontsize=12, fontweight="bold")
    ax.set_xlabel(f"Reference Value (True{scale_suffix})", fontsize=10)
    ax.set_ylabel(batch.get_working_value_label(), fontsize=10)
    ax.legend(loc="lower right")
    ax.grid(True, linestyle=":", alpha=0.6)

    return ax
