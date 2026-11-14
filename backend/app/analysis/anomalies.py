"""Multivariate anomaly detection: Isolation Forest, Local Outlier Factor and Mahalanobis distance.

Unlike univariate outliers, anomalies are records whose *combination* of values is unusual. The tool only
activates when the dataset has enough numeric features and rows for the methods to be meaningful.
"""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.covariance import EmpiricalCovariance
from sklearn.decomposition import PCA
from sklearn.ensemble import IsolationForest
from sklearn.neighbors import LocalOutlierFactor
from sklearn.preprocessing import RobustScaler

from app.analysis.context import AnalysisContext
from app.core.sanitize import display_value, safe_float

MIN_FEATURES = 3
MIN_ROWS = 100


def feature_columns(ctx: AnalysisContext) -> list[str]:
    out = []
    for c in ctx.schema.numeric():
        cs = ctx.schema[c]
        if cs.n_unique > 10 and cs.missing_pct < 50:
            out.append(c)
    return out[:40]


def applicability(ctx: AnalysisContext) -> tuple[bool, str, list[str]]:
    feats = feature_columns(ctx)
    if len(feats) < MIN_FEATURES:
        return False, f"Needs at least {MIN_FEATURES} continuous numeric features; found {len(feats)}. With fewer features, anomalies are just univariate outliers (see Outliers).", feats
    if ctx.n_rows < MIN_ROWS:
        return False, f"Needs at least {MIN_ROWS} rows for stable anomaly scores; found {ctx.n_rows}.", feats
    return True, "", feats


def run(ctx: AnalysisContext, contamination: float = 0.02, n_neighbors: int = 20, max_sample: int = 20000,
        top_rows: int = 100) -> dict[str, Any]:
    ok, reason, feats = applicability(ctx)
    if not ok:
        return {"active": False, "reason": reason, "features": feats}
    contamination = float(min(0.2, max(0.001, contamination)))
    df = ctx.df
    if len(df) > max_sample:
        df = df.sample(max_sample, random_state=ctx.seed)
        ctx.sampled_tools.add("anomaly detection")
    X = pd.DataFrame({c: ctx.num(c, df) for c in feats}).replace([np.inf, -np.inf], np.nan)
    X = X.loc[:, X.std() > 0]
    feats = list(X.columns)
    if len(feats) < MIN_FEATURES:
        return {"active": False, "reason": "Too few features with variation.", "features": feats}
    X = X[X.notna().mean(axis=1) >= 0.5]
    med = X.median()
    Xf = X.fillna(med)
    n = len(Xf)
    if n < MIN_ROWS:
        return {"active": False, "reason": f"Only {n} rows have enough non-missing numeric values.", "features": feats}
    scaler = RobustScaler()
    Z = np.clip(scaler.fit_transform(Xf), -50, 50)
    seed = ctx.seed

    iso = IsolationForest(n_estimators=200, contamination=contamination, random_state=seed, n_jobs=1)
    iso.fit(Z)
    iso_score = -iso.score_samples(Z)
    iso_flag = iso.predict(Z) == -1
    iso_cut = float(np.quantile(iso_score, 1 - contamination))

    k = int(max(5, min(n_neighbors, n - 1)))
    lof_n = min(n, 10000)
    lof_idx = np.arange(n) if n <= lof_n else np.random.default_rng(seed).choice(n, lof_n, replace=False)
    lof = LocalOutlierFactor(n_neighbors=k, contamination=contamination)
    lof_flag = np.zeros(n, bool)
    lof_score = np.full(n, np.nan)
    lof_flag[lof_idx] = lof.fit_predict(Z[lof_idx]) == -1
    lof_score[lof_idx] = -lof.negative_outlier_factor_

    p = Z.shape[1]
    maha_flag = np.zeros(n, bool)
    d2 = np.full(n, np.nan)
    if p <= 30:
        try:
            cov = EmpiricalCovariance().fit(Z)
            d2 = cov.mahalanobis(Z)
            maha_flag = d2 > stats.chi2.ppf(0.999, p)
        except Exception:
            pass
    votes = iso_flag.astype(int) + lof_flag.astype(int) + maha_flag.astype(int)
    consensus = votes >= 2

    # ---- why was it flagged? per-feature robust deviation (model-agnostic approximation) ----
    medv = Xf.median().to_numpy()
    mad = (Xf - Xf.median()).abs().median().to_numpy() * 1.4826
    sd = Xf.std().to_numpy()
    scale = np.where(mad > 0, mad, np.where(sd > 0, sd, 1.0))
    order = np.argsort(-iso_score)
    idx_labels = Xf.index.to_numpy()
    rows_out = []
    for i in order[:top_rows]:
        dev = (Xf.iloc[i].to_numpy() - medv) / scale
        top = np.argsort(-np.abs(dev))[:3]
        reasons = []
        for j in top:
            col = feats[j]
            pct = float((Xf[col] <= Xf.iloc[i, j]).mean() * 100)
            reasons.append({"column": col, "value": safe_float(Xf.iloc[i, j]), "median": safe_float(medv[j]), "robust_z": safe_float(dev[j], 2),
                            "percentile": round(pct, 1), "direction": "above" if dev[j] > 0 else "below",
                            "text": f"{col} = {Xf.iloc[i, j]:.4g} is {abs(dev[j]):.1f} robust SDs {'above' if dev[j] > 0 else 'below'} the median ({medv[j]:.4g}), at the {pct:.1f}th percentile."})
        methods = [m for m, f in (("Isolation Forest", iso_flag[i]), ("LOF", lof_flag[i]), ("Mahalanobis", maha_flag[i])) if f]
        rows_out.append({"index": int(idx_labels[i]), "iso_score": float(iso_score[i]), "lof": safe_float(lof_score[i]), "mahalanobis_d2": safe_float(d2[i]),
                         "flagged_by": methods, "votes": int(votes[i]), "reasons": reasons,
                         "summary": f"Flagged mainly because {reasons[0]['column']} is {reasons[0]['direction']} typical" + (f" and {reasons[1]['column']} is {reasons[1]['direction']} typical" if len(reasons) > 1 else "") + ".",
                         "values": {c: safe_float(Xf.iloc[i][c]) for c in feats[:12]}})

    # ---- 2-D projection for orientation ----
    pca = PCA(n_components=2, random_state=seed).fit(Z)
    sel = np.random.default_rng(seed).choice(n, min(n, 3000), replace=False)
    sel = np.union1d(sel, np.flatnonzero(iso_flag)[:400])
    proj = pca.transform(Z[sel])
    hist_counts, hist_edges = np.histogram(iso_score, bins=30)
    return {
        "active": True, "features": feats, "n_rows_scored": int(n), "sampled": bool(len(ctx.df) > max_sample),
        "config": {"contamination": contamination, "n_estimators": 200, "n_neighbors": k, "scaling": "robust (median/IQR)", "lof_rows": int(len(lof_idx))},
        "counts": {"isolation_forest": int(iso_flag.sum()), "lof": int(lof_flag.sum()), "mahalanobis": int(maha_flag.sum()), "consensus": int(consensus.sum()),
                   "iso_and_lof": int((iso_flag & lof_flag).sum()), "any": int((votes >= 1).sum())},
        "pct": {"isolation_forest": 100 * float(iso_flag.mean()), "consensus": 100 * float(consensus.mean())},
        "score_hist": {"counts": hist_counts.tolist(), "edges": hist_edges.tolist(), "cutoff": iso_cut},
        "projection": {"x": proj[:, 0].tolist(), "y": proj[:, 1].tolist(), "flag": iso_flag[sel].astype(int).tolist(),
                       "consensus": consensus[sel].astype(int).tolist(), "index": [int(idx_labels[i]) for i in sel],
                       "explained_variance": [float(v) for v in pca.explained_variance_ratio_]},
        "rows": rows_out,
        "note": "Anomalies are unusual combinations of values; they are not necessarily errors. The flagged share is set by the contamination parameter, so counts are a ranking cut-off.",
    }
