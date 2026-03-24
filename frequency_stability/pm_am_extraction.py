from __future__ import annotations

import numpy as np

from frequency_stability.amplitude_noise import compute_fractional_amplitude
from frequency_stability.phase_noise import extract_phase_residuals


# Extract both PM and AM signals from the same I/Q data in one call.
#
# Delegates to extract_phase_residuals() and compute_fractional_amplitude()
# — no duplicated math. This function is purely coordination, guaranteeing
# that PM and AM are always extracted from the same I/Q arrays.
#
# Returns (phase_residuals_radians, fractional_amplitude).
def extract_pm_and_am(
    i_data: np.ndarray,
    q_data: np.ndarray,
    sample_rate_hz: float,
    detrend_degree: int = 1,
) -> tuple[np.ndarray, np.ndarray]:
    phase_residuals_radians = extract_phase_residuals(
        i_data, q_data, sample_rate_hz, detrend_degree
    )
    fractional_amplitude = compute_fractional_amplitude(i_data, q_data)
    return phase_residuals_radians, fractional_amplitude
