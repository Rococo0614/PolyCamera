"""Selective-risk summaries used by synthetic confidence diagnostics."""

from __future__ import annotations

import numpy as np
from scipy.stats import spearmanr


def risk_coverage_summary(
    error: np.ndarray,
    confidence: np.ndarray,
    *,
    mask: np.ndarray | None = None,
    coverages: tuple[float, ...] = (1.0, 0.9, 0.8, 0.5),
) -> dict[str, float | dict[str, float] | int]:
    err = np.asarray(error, dtype=np.float64)
    conf = np.asarray(confidence, dtype=np.float64)
    valid = np.isfinite(err) & np.isfinite(conf)
    if mask is not None:
        valid &= np.asarray(mask, dtype=bool)
    err = err[valid]
    conf = conf[valid]
    if err.size == 0:
        raise ValueError("No finite samples for risk-coverage evaluation")
    order = np.argsort(-conf, kind="stable")
    sorted_error = err[order]
    cumulative_risk = np.cumsum(sorted_error) / np.arange(1, err.size + 1)
    coverage_axis = np.arange(1, err.size + 1) / err.size
    risks = {}
    for coverage in coverages:
        count = max(1, min(err.size, int(np.ceil(float(coverage) * err.size))))
        risks[f"{coverage:.2f}"] = float(np.mean(sorted_error[:count]))
    correlation = spearmanr(conf, -err).statistic
    if not np.isfinite(correlation):
        correlation = 0.0
    return {
        "samples": int(err.size),
        "aurc": float(np.trapezoid(cumulative_risk, coverage_axis)),
        "mean_error": float(np.mean(err)),
        "spearman_confidence_negative_error": float(correlation),
        "risk_at_coverage": risks,
    }
