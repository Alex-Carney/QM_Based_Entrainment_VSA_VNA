from __future__ import annotations

from dataclasses import dataclass

import numpy as np


# Result of an emission frequency sweep (spectrum analyzer mode).
# Contains averaged I/Q data and derived power/phase across IF frequencies.
@dataclass
class EmissionSweepResult:

    # IF frequencies swept by the OPX NCO. Shape: [n_frequencies]
    if_frequency_axis_hz: np.ndarray

    # Absolute RF frequencies (LO + IF) for plotting. Shape: [n_frequencies]
    absolute_frequency_axis_hz: np.ndarray

    # Coherent mean of I quadrature across averages. Shape: [n_frequencies]
    i_averaged: np.ndarray

    # Coherent mean of Q quadrature across averages. Shape: [n_frequencies]
    q_averaged: np.ndarray

    # Incoherent average power in dBm. Shape: [n_frequencies]
    power_dbm_averaged: np.ndarray

    # Phase from averaged I/Q in radians. Shape: [n_frequencies]
    phase_radians_averaged: np.ndarray

    # Total wall-clock time for the acquisition
    elapsed_seconds: float


# Result of a gapless time-domain capture at a single IF frequency.
# Contains contiguous I/Q time series for Allan deviation analysis.
# The NCO runs freely (no phase resets) so phase history is preserved.
@dataclass
class GaplessTrackingResult:

    # Contiguous I quadrature time series. Shape: [n_samples]
    i_raw: np.ndarray

    # Contiguous Q quadrature time series. Shape: [n_samples]
    q_raw: np.ndarray

    # Time between consecutive samples in nanoseconds (= readout pulse length)
    sampling_interval_ns: int

    # The IF frequency the NCO was parked at during capture
    if_frequency_hz: float

    # Total wall-clock time for the acquisition
    elapsed_seconds: float
