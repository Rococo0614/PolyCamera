"""Compact polarimetric measurement, representation and geometry utilities."""

from .physics import ANALYZER_ANGLES_DEG, analyze_stokes, solve_stokes
from .measurement import analyzer_matrix, estimate_stokes_wls
from .geometry import integrate_perspective_normals, normal_angular_metrics
from .sfp import analytic_normal_candidates

__all__ = [
    "ANALYZER_ANGLES_DEG",
    "analyze_stokes",
    "solve_stokes",
    "analyzer_matrix",
    "estimate_stokes_wls",
    "integrate_perspective_normals",
    "normal_angular_metrics",
    "analytic_normal_candidates",
]
