from __future__ import annotations

import numpy as np
from scipy.signal import welch


# Compute single-sideband phase noise L(f) from two tiers of I/Q data
# and stitch them at a crossover frequency.
#
# Each tier's I/Q time series is converted to instantaneous phase, linearly
# detrended (removes carrier drift), and the phase PSD is computed via Welch's
# method. The two PSDs are validated for consistency in their overlap region,
# then hard-cut at crossover_frequency_hz and concatenated.
#
# This is the standard approach used by commercial phase noise analyzers
# (Keysight E5052B, R&S FSWP): multiple sample rates, stitched PSDs.
#
# Returns (offset_frequency_hz, phase_noise_dbc_per_hz).
def compute_and_stitch_phase_noise(
    fast_i: np.ndarray,
    fast_q: np.ndarray,
    fast_sample_rate_hz: float,
    slow_i: np.ndarray,
    slow_q: np.ndarray,
    slow_sample_rate_hz: float,
    crossover_frequency_hz: float = 10_000.0,
    fast_welch_nperseg: int = 1024,
    slow_welch_nperseg: int = 8192,
    overlap_tolerance_db: float = 3.0,
) -> tuple[np.ndarray, np.ndarray]:

    # Compute L(f) for each tier independently
    fast_offset_frequency, fast_phase_noise = _compute_phase_noise_psd(
        fast_i, fast_q, fast_sample_rate_hz, fast_welch_nperseg
    )
    slow_offset_frequency, slow_phase_noise = _compute_phase_noise_psd(
        slow_i, slow_q, slow_sample_rate_hz, slow_welch_nperseg
    )

    # Validate overlap region
    _validate_overlap(
        fast_offset_frequency, fast_phase_noise,
        slow_offset_frequency, slow_phase_noise,
        overlap_tolerance_db,
    )

    # Hard cut: slow tier below crossover, fast tier at/above crossover
    slow_mask = slow_offset_frequency < crossover_frequency_hz
    fast_mask = fast_offset_frequency >= crossover_frequency_hz

    stitched_offset_frequency = np.concatenate([
        slow_offset_frequency[slow_mask],
        fast_offset_frequency[fast_mask],
    ])
    stitched_phase_noise = np.concatenate([
        slow_phase_noise[slow_mask],
        fast_phase_noise[fast_mask],
    ])

    return stitched_offset_frequency, stitched_phase_noise


# Compute single-sideband phase noise L(f) in dBc/Hz from I/Q time series.
#
# Steps:
#   1. Compute instantaneous phase via arctan2, unwrap
#   2. Remove linear trend (carrier frequency drift)
#   3. Compute one-sided PSD of phase residuals via Welch's method
#   4. Convert to L(f) = 10*log10(S_phi / 2) per IEEE definition
def _compute_phase_noise_psd(
    i_data: np.ndarray,
    q_data: np.ndarray,
    sample_rate_hz: float,
    welch_nperseg: int,
) -> tuple[np.ndarray, np.ndarray]:

    # Instantaneous phase (unwrapped)
    phase_radians = np.unwrap(np.arctan2(q_data, i_data))

    # Remove linear trend (carrier drift)
    time_axis_seconds = np.arange(len(phase_radians)) / sample_rate_hz
    slope, intercept = np.polyfit(time_axis_seconds, phase_radians, 1)
    phase_residuals = phase_radians - (slope * time_axis_seconds + intercept)

    # One-sided PSD of phase residuals (rad^2/Hz)
    offset_frequency, psd_phase_rad_squared = welch(
        phase_residuals,
        fs=sample_rate_hz,
        nperseg=welch_nperseg,
        return_onesided=True,
    )

    # Skip DC bin to avoid log10(0)
    valid_bins = offset_frequency > 0
    offset_frequency = offset_frequency[valid_bins]
    psd_phase_rad_squared = psd_phase_rad_squared[valid_bins]

    # Convert to L(f) in dBc/Hz: IEEE definition is S_phi(f) / 2
    phase_noise_dbc_per_hz = 10.0 * np.log10(psd_phase_rad_squared / 2.0)

    return offset_frequency, phase_noise_dbc_per_hz


# Check that the fast and slow PSDs agree in their overlap region.
# Prints a warning if the median difference exceeds tolerance_db.
def _validate_overlap(
    fast_offset_frequency: np.ndarray,
    fast_phase_noise: np.ndarray,
    slow_offset_frequency: np.ndarray,
    slow_phase_noise: np.ndarray,
    tolerance_db: float,
) -> None:

    # Overlap region: frequencies present in both tiers
    overlap_min = max(slow_offset_frequency[0], fast_offset_frequency[0])
    overlap_max = min(slow_offset_frequency[-1], fast_offset_frequency[-1])

    if overlap_min >= overlap_max:
        print("WARNING: No overlap region between fast and slow tiers — "
              "cannot validate PSD consistency")
        return

    # Interpolate fast tier onto slow tier's frequency grid in the overlap
    slow_overlap_mask = (
        (slow_offset_frequency >= overlap_min)
        & (slow_offset_frequency <= overlap_max)
    )
    slow_overlap_frequencies = slow_offset_frequency[slow_overlap_mask]
    slow_overlap_values = slow_phase_noise[slow_overlap_mask]

    fast_overlap_values = np.interp(
        slow_overlap_frequencies, fast_offset_frequency, fast_phase_noise
    )

    median_difference_db = np.median(np.abs(fast_overlap_values - slow_overlap_values))

    if median_difference_db > tolerance_db:
        print(
            f"WARNING: Phase noise PSDs disagree by {median_difference_db:.1f} dB "
            f"(median) in overlap region [{overlap_min:.0f} Hz, {overlap_max:.0f} Hz]. "
            f"Tolerance is {tolerance_db:.1f} dB. Possible causes: "
            f"non-stationarity, calibration mismatch, or insufficient averaging."
        )
    else:
        print(
            f"Overlap validation passed: {median_difference_db:.1f} dB median "
            f"difference in [{overlap_min:.0f} Hz, {overlap_max:.0f} Hz]"
        )
