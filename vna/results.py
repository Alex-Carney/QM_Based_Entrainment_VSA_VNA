from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class TraceResult:
    """Result of a single VNA sweep acquisition.

    Contains both per-sweep raw data (for Allan deviation analysis)
    and pre-computed averaged power/phase traces.
    """

    frequency_axis_hz: np.ndarray
    """Absolute frequencies in Hz. Shape: [n_frequencies]."""

    i_raw: np.ndarray
    """Raw I quadrature for every sweep. Shape: [n_averages, n_frequencies]."""

    q_raw: np.ndarray
    """Raw Q quadrature for every sweep. Shape: [n_averages, n_frequencies]."""

    i_averaged: np.ndarray
    """Coherently averaged I quadrature. Shape: [n_frequencies]."""

    q_averaged: np.ndarray
    """Coherently averaged Q quadrature. Shape: [n_frequencies]."""

    power_dbm_averaged: np.ndarray
    """Incoherent average power in dBm. Shape: [n_frequencies]."""

    phase_radians_averaged: np.ndarray
    """Unwrapped, detrended phase in radians. Shape: [n_frequencies]."""

    power_dbm_per_sweep: np.ndarray
    """Power in dBm for each individual sweep. Shape: [n_averages, n_frequencies]."""

    phase_radians_per_sweep: np.ndarray
    """Unwrapped, detrended phase per sweep in radians. Shape: [n_averages, n_frequencies]."""

    elapsed_seconds: float
    """Total wall-clock time for the acquisition."""

    sampling_time_per_average: float
    """Approximate time per single sweep (elapsed / n_averages)."""
