from __future__ import annotations

import numpy as np

from frequency_stability.allan_deviation import compute_oadev
from frequency_stability.amplitude_noise import compute_amplitude_oadev
from frequency_stability.phase_noise import extract_phase_residuals


# Generic Allan variance stitching. Takes pre-computed per-tier OADEV
# results (taus, adev), squares to variance, and concatenates at crossover.
# Works for both PM and AM — the function doesn't know the signal type.
#
# Returns (taus, allan_variance).
def stitch_allan_variance(
    fast_taus: np.ndarray,
    fast_adev: np.ndarray,
    slow_taus: np.ndarray,
    slow_adev: np.ndarray,
    crossover_tau_seconds: float | None = None,
    label: str = "Allan variance",
) -> tuple[np.ndarray, np.ndarray]:
    fast_avar = fast_adev ** 2
    slow_avar = slow_adev ** 2

    # Default crossover: slow tier's shortest tau
    if crossover_tau_seconds is None:
        crossover_tau_seconds = slow_taus[0]

    # Gap-closing: fast tier below first slow tau, slow tier at/above
    slow_mask = slow_taus >= crossover_tau_seconds
    if np.any(slow_mask):
        first_slow_tau = slow_taus[slow_mask][0]
        fast_mask = fast_taus < first_slow_tau
    else:
        fast_mask = np.ones(len(fast_taus), dtype=bool)

    stitched_taus = np.concatenate([fast_taus[fast_mask], slow_taus[slow_mask]])
    stitched_avar = np.concatenate([fast_avar[fast_mask], slow_avar[slow_mask]])

    print(
        f"{label} stitching: {np.sum(fast_mask)} fast + "
        f"{np.sum(slow_mask)} slow tau points "
        f"(crossover at tau = {crossover_tau_seconds:.2e} s)"
    )

    return stitched_taus, stitched_avar


# Legacy convenience wrapper — keeps the old I/Q signature for backward
# compatibility. New code should use extract_pm_and_am() + compute_oadev()
# + stitch_allan_variance() directly.
#
# Returns (taus, allan_variance).
def compute_and_stitch_allan_variance(
    fast_i: np.ndarray,
    fast_q: np.ndarray,
    fast_sample_rate_hz: float,
    slow_i: np.ndarray,
    slow_q: np.ndarray,
    slow_sample_rate_hz: float,
    carrier_frequency_hz: float,
    crossover_tau_seconds: float | None = None,
    detrend_degree: int = 1,
) -> tuple[np.ndarray, np.ndarray]:
    fast_phase_residuals = extract_phase_residuals(
        fast_i, fast_q, fast_sample_rate_hz, detrend_degree
    )
    slow_phase_residuals = extract_phase_residuals(
        slow_i, slow_q, slow_sample_rate_hz, detrend_degree
    )
    fast_taus, fast_adev, _, _ = compute_oadev(
        fast_phase_residuals, fast_sample_rate_hz, carrier_frequency_hz
    )
    slow_taus, slow_adev, _, _ = compute_oadev(
        slow_phase_residuals, slow_sample_rate_hz, carrier_frequency_hz
    )
    return stitch_allan_variance(
        fast_taus, fast_adev, slow_taus, slow_adev,
        crossover_tau_seconds, "PM Allan variance"
    )


# Compute stitched AM Allan VARIANCE from pre-extracted fractional amplitude.
# Uses data_type="freq" via compute_amplitude_oadev because m(t) is a
# dimensionless fractional quantity.
#
# Returns (taus, allan_variance).
def compute_and_stitch_am_allan_variance(
    fast_fractional_amplitude: np.ndarray,
    fast_sample_rate_hz: float,
    slow_fractional_amplitude: np.ndarray,
    slow_sample_rate_hz: float,
    crossover_tau_seconds: float | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    fast_taus, fast_adev, _, _ = compute_amplitude_oadev(
        fast_fractional_amplitude, fast_sample_rate_hz
    )
    slow_taus, slow_adev, _, _ = compute_amplitude_oadev(
        slow_fractional_amplitude, slow_sample_rate_hz
    )
    return stitch_allan_variance(
        fast_taus, fast_adev, slow_taus, slow_adev,
        crossover_tau_seconds, "AM Allan variance"
    )
