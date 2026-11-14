"""Static report figures (matplotlib / Agg). Restrained palette, consistent typography."""
from __future__ import annotations

import io
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

INK, MUTED, GRID, ACCENT, ACCENT2, WARN = "#1d2433", "#6b7589", "#e3e7ee", "#2f5bd8", "#9aa7c2", "#c2410c"
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 8.5, "axes.edgecolor": GRID, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
    "axes.titlesize": 9.5, "axes.titleweight": "bold", "axes.titlecolor": INK, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "figure.dpi": 100, "savefig.dpi": 170, "legend.frameon": False,
})


def _png(fig) -> bytes:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def missing_bar(rows: list[dict[str, Any]]) -> bytes | None:
    rows = [r for r in rows if r["missing"] > 0][:15]
    if not rows:
        return None
    fig, ax = plt.subplots(figsize=(6.4, 0.32 * len(rows) + 0.9))
    names = [r["column"] for r in rows][::-1]
    vals = [r["missing_pct"] for r in rows][::-1]
    ax.barh(names, vals, color=ACCENT, height=0.62)
    for i, v in enumerate(vals):
        ax.text(v + max(vals) * 0.01, i, f"{v:.1f}%", va="center", fontsize=7.5, color=MUTED)
    ax.set_xlabel("Missing values (%)")
    ax.set_title("Missing values by column")
    ax.grid(axis="y", visible=False)
    return _png(fig)


def corr_heatmap(cols: list[str], matrix: list[list[float | None]], method: str) -> bytes | None:
    if len(cols) < 2:
        return None
    m = np.array([[np.nan if v is None else v for v in row] for row in matrix], dtype=float)
    k = len(cols)
    size = min(9, max(4.2, 0.55 * k + 2))
    fig, ax = plt.subplots(figsize=(size, size * 0.86))
    im = ax.imshow(m, cmap="RdBu_r", vmin=-1, vmax=1)
    ax.set_xticks(range(k))
    ax.set_yticks(range(k))
    ax.set_xticklabels(cols, rotation=45, ha="right", fontsize=7.5)
    ax.set_yticklabels(cols, fontsize=7.5)
    ax.grid(False)
    if k <= 12:
        for i in range(k):
            for j in range(k):
                if not np.isnan(m[i, j]):
                    ax.text(j, i, f"{m[i, j]:.2f}", ha="center", va="center", fontsize=7, color="white" if abs(m[i, j]) > 0.6 else INK)
    cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    cb.ax.tick_params(labelsize=7)
    ax.set_title(f"{method.capitalize()} correlation")
    return _png(fig)


def histograms(items: list[dict[str, Any]]) -> bytes | None:
    """items: distribution() results."""
    if not items:
        return None
    k = len(items)
    cols = 2 if k > 1 else 1
    rows = (k + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(6.6, 2.1 * rows), squeeze=False)
    for ax, d in zip(axes.ravel(), items):
        e = np.array(d["hist"]["edges"])
        ax.bar(e[:-1], d["hist"]["counts"], width=np.diff(e), align="edge", color=ACCENT2, edgecolor="white", linewidth=0.4)
        st = d["stats"]
        ax.axvline(st["median"], color=ACCENT, lw=1.3, label=f"median {st['median']:.3g}")
        ax.axvline(st["mean"], color=WARN, lw=1.1, ls="--", label=f"mean {st['mean']:.3g}")
        ax.set_title(d["column"])
        ax.legend(fontsize=6.5, loc="upper right")
        ax.tick_params(labelsize=7)
        if d.get("scale") == "log":
            ax.set_xscale("log")
    for ax in axes.ravel()[k:]:
        ax.axis("off")
    fig.tight_layout()
    return _png(fig)


def category_bars(items: list[dict[str, Any]]) -> bytes | None:
    """items: (column, top rows) dicts from categorical.profile."""
    if not items:
        return None
    k = len(items)
    cols = 2 if k > 1 else 1
    rows = (k + cols - 1) // cols
    fig, axes = plt.subplots(rows, cols, figsize=(6.6, 2.3 * rows), squeeze=False)
    for ax, it in zip(axes.ravel(), items):
        top = it["top"][:8][::-1]
        ax.barh([t["value"][:22] for t in top], [t["pct"] for t in top], color=ACCENT, height=0.62)
        ax.set_title(it["column"])
        ax.set_xlabel("% of rows", fontsize=7)
        ax.grid(axis="y", visible=False)
        ax.tick_params(labelsize=7)
    for ax in axes.ravel()[k:]:
        ax.axis("off")
    fig.tight_layout()
    return _png(fig)


def relationship_fig(d: dict[str, Any]) -> bytes | None:
    kind = d.get("kind")
    if kind == "num_num" and d.get("points"):
        fig, ax = plt.subplots(figsize=(5.2, 3.4))
        ax.scatter(d["points"]["x"], d["points"]["y"], s=7, color=ACCENT, alpha=0.35, linewidths=0)
        r = d["regression"]
        ax.plot([r["x0"], r["x1"]], [r["intercept"] + r["slope"] * r["x0"], r["intercept"] + r["slope"] * r["x1"]], color=WARN, lw=1.4, label="linear fit")
        if d.get("lowess"):
            ax.plot(d["lowess"]["x"], d["lowess"]["y"], color=INK, lw=1.2, ls="--", label="LOWESS")
        ax.set_xlabel(d["x"])
        ax.set_ylabel(d["y"])
        ax.set_title(f"{d['y']} vs {d['x']} (Pearson r = {d['pearson']['r']:.2f})")
        ax.legend(fontsize=7)
        return _png(fig)
    if kind == "cat_num" and d.get("groups"):
        gs = sorted(d["groups"], key=lambda g: g["median"])[:12]
        fig, ax = plt.subplots(figsize=(5.8, 0.34 * len(gs) + 1.3))
        ax.boxplot([g["values"] for g in gs], orientation="horizontal", tick_labels=[str(g["group"])[:22] for g in gs], showfliers=False, patch_artist=True,
                   boxprops=dict(facecolor=ACCENT2, edgecolor=ACCENT), medianprops=dict(color=INK), whiskerprops=dict(color=ACCENT), capprops=dict(color=ACCENT))
        ax.set_xlabel(d["numeric"])
        ax.set_title(f"{d['numeric']} by {d['category']}")
        ax.grid(axis="y", visible=False)
        return _png(fig)
    if kind == "cat_cat" and d.get("counts"):
        arr = np.array(d["row_pct"])
        fig, ax = plt.subplots(figsize=(5.8, 0.4 * len(d["rows"]) + 1.6))
        left = np.zeros(len(d["rows"]))
        cmap = plt.get_cmap("Blues")
        for j, c in enumerate(d["cols"]):
            ax.barh([str(r)[:22] for r in d["rows"]], arr[:, j], left=left, label=str(c)[:18], color=cmap(0.3 + 0.6 * j / max(1, len(d["cols"]) - 1)))
            left += arr[:, j]
        ax.set_xlabel("Row %")
        ax.set_title(f"{d['a']} × {d['b']}")
        ax.legend(fontsize=6.5, ncol=min(4, len(d["cols"])), loc="upper center", bbox_to_anchor=(0.5, -0.18))
        ax.grid(axis="y", visible=False)
        return _png(fig)
    return None


def outlier_bars(cols: dict[str, Any], order: list[str]) -> bytes | None:
    order = [c for c in order if cols[c]["iqr"]["count"] > 0][:12]
    if not order:
        return None
    fig, ax = plt.subplots(figsize=(6.4, 0.34 * len(order) + 1))
    names = order[::-1]
    ax.barh(names, [cols[c]["iqr"]["pct"] for c in names], color=ACCENT, height=0.6)
    ax.set_xlabel("Share of values outside IQR fences (%)")
    ax.set_title("IQR outliers by column")
    ax.grid(axis="y", visible=False)
    return _png(fig)


def anomaly_projection(an: dict[str, Any]) -> bytes | None:
    pr = an.get("projection")
    if not pr:
        return None
    x, y, f, c = np.array(pr["x"]), np.array(pr["y"]), np.array(pr["flag"]), np.array(pr["consensus"])
    fig, ax = plt.subplots(figsize=(5.4, 3.6))
    ax.scatter(x[f == 0], y[f == 0], s=6, color=ACCENT2, alpha=0.45, linewidths=0, label="normal")
    ax.scatter(x[(f == 1) & (c == 0)], y[(f == 1) & (c == 0)], s=14, color=ACCENT, linewidths=0, label="flagged (Isolation Forest)")
    ax.scatter(x[c == 1], y[c == 1], s=18, color=WARN, linewidths=0, label="flagged by ≥2 methods")
    ev = pr["explained_variance"]
    ax.set_xlabel(f"PC1 ({ev[0]:.0%} of variance)")
    ax.set_ylabel(f"PC2 ({ev[1]:.0%})")
    ax.set_title("Anomalies in two principal components")
    ax.legend(fontsize=7)
    return _png(fig)


def timeseries_fig(ts: dict[str, Any]) -> bytes | None:
    import pandas as pd
    x = pd.to_datetime(ts["x"])
    y = np.array([np.nan if v is None else v for v in ts["y"]], dtype=float)
    rm = np.array([np.nan if v is None else v for v in ts["rolling_mean"]], dtype=float)
    fig, ax = plt.subplots(figsize=(6.6, 3))
    ax.plot(x, y, color=ACCENT2, lw=1, label=f"{ts['freq']} {ts['agg']}")
    ax.plot(x, rm, color=ACCENT, lw=1.6, label=f"rolling mean ({ts['window']})")
    for s in ts["spikes"][:6]:
        ax.scatter([pd.Timestamp(s["x"])], [s["y"]], color=WARN, s=18, zorder=3)
    ax.set_title(f"{'Records' if not ts['metric'] else ts['metric']} over time ({ts['date_column']})")
    ax.legend(fontsize=7)
    fig.autofmt_xdate()
    return _png(fig)
