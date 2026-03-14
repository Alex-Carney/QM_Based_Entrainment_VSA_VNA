from __future__ import annotations

import numpy as np
from scipy.signal import welch


# Detrend unwrapped phase by removing a polynomial fit.
#
# degree=1 (linear, default): removes mean frequency offset. Use for short
# captures where oscillator drift is negligible.
#
# degree=2 (quadratic): also removes linear frequency drift (frequency
# changing over time). Use for long captures (> 1 second) where the
# oscillator drifts significantly.
#
# degree > 2: NEVER. Higher-order polynomial detrending suppresses real
# low-frequency phase noise. The detrending polynomial "eats" the very
# signal you're trying to measure (Rubiola, Chapter 5).
#
# Takes already-unwrapped phase in radians.
# Use extract_phase_residuals() for the full I/Q → residuals pipeline.
def detrend_phase(
    phase_radians: np.ndarray,
    sample_rate_hz: float,
    detrend_degree: int = 1,
) -> np.ndarray:
    assert detrend_degree in (1, 2), (
        f"detrend_degree={detrend_degree} — must be 1 (linear) or 2 (quadratic). "
        f"Higher orders suppress real low-frequency phase noise."
    )

    time_axis_seconds = np.arange(len(phase_radians)) / sample_rate_hz
    polynomial_coefficients = np.polyfit(time_axis_seconds, phase_radians, detrend_degree)
    polynomial_fit = np.polyval(polynomial_coefficients, time_axis_seconds)
    phase_residuals_radians = phase_radians - polynomial_fit

    return phase_residuals_radians


# Extract detrended phase residuals from raw I/Q data in one call.
#
# Pipeline: arctan2(Q, I) → unwrap → polynomial detrend.
#
# This is the primary entry point for analysis scripts that need phase
# residuals for BOTH PSD and OADEV computation. Call this once, then pass
# the result to compute_phase_noise_psd() or compute_oadev().
def extract_phase_residuals(
    i_data: np.ndarray,
    q_data: np.ndarray,
    sample_rate_hz: float,
    detrend_degree: int = 1,
) -> np.ndarray:
    phase_radians = np.unwrap(np.arctan2(q_data, i_data))
    phase_residuals_radians = detrend_phase(phase_radians, sample_rate_hz, detrend_degree)
    return phase_residuals_radians


# Compute single-sideband phase noise L(f) in dBc/Hz from I/Q time series.
#
# Full pipeline: arctan2 → unwrap → detrend → Welch PSD → L(f).
# Calls extract_phase_residuals() internally.
#
# L(f) = 10 * log10( S_phi(f) / 2 )  per IEEE definition, where S_phi is
# the one-sided PSD of phase fluctuations in rad^2/Hz. The factor of 2
# converts from double-sideband to single-sideband.
#
# The DC bin (f=0) is excluded to avoid log10(0).
def compute_phase_noise_psd(
    i_data: np.ndarray,
    q_data: np.ndarray,
    sample_rate_hz: float,
    welch_nperseg: int = 8192,
    detrend_degree: int = 1,
) -> tuple[np.ndarray, np.ndarray]:
    phase_residuals = extract_phase_residuals(
        i_data, q_data, sample_rate_hz, detrend_degree
    )

    # One-sided PSD of phase residuals (rad^2/Hz)
    offset_frequency_hz, psd_phase_rad_squared = welch(
        phase_residuals,
        fs=sample_rate_hz,
        nperseg=welch_nperseg,
        return_onesided=True,
    )

    # Skip DC bin to avoid log10(0)
    valid_bins = offset_frequency_hz > 0
    offset_frequency_hz = offset_frequency_hz[valid_bins]
    psd_phase_rad_squared = psd_phase_rad_squared[valid_bins]

    # Convert to L(f) in dBc/Hz: IEEE definition is S_phi(f) / 2
    phase_noise_dbc_per_hz = 10.0 * np.log10(psd_phase_rad_squared / 2.0)

    return offset_frequency_hz, phase_noise_dbc_per_hz
