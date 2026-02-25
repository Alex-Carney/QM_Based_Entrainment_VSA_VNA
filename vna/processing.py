from __future__ import annotations

import numpy as np
from scipy.signal import detrend


# Convert I/Q data to power in dBm (assuming 50 ohm impedance).
# attenuation_db: external attenuation to add to the result.
def compute_power_dbm(
    i_data: np.ndarray,
    q_data: np.ndarray,
    attenuation_db: float = 0.0,
) -> np.ndarray:
    amplitude = np.sqrt(i_data**2 + q_data**2)
    power_watts = amplitude**2 / 50.0
    power_milliwatts = power_watts * 1000.0
    power_dbm = 10.0 * np.log10(power_milliwatts) + attenuation_db
    return power_dbm


# Compute unwrapped, detrended phase from I/Q data.
# Works with 1D [n_frequencies] or 2D [n_averages, n_frequencies].
def compute_phase_radians(
    i_data: np.ndarray,
    q_data: np.ndarray,
) -> np.ndarray:
    raw_phase = np.angle(i_data + 1j * q_data)
    unwrapped_phase = np.unwrap(raw_phase, axis=-1)
    detrended_phase = detrend(unwrapped_phase, axis=-1)
    return detrended_phase


# Divide signal by baseline in the complex domain.
# Returns (corrected_i, corrected_q).
def compute_baseline_corrected(
    signal_i: np.ndarray,
    signal_q: np.ndarray,
    baseline_i: np.ndarray,
    baseline_q: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    signal_complex = signal_i + 1j * signal_q
    baseline_complex = baseline_i + 1j * baseline_q
    corrected_complex = signal_complex / baseline_complex
    return corrected_complex.real, corrected_complex.imag
