from __future__ import annotations

import numpy as np

from frequency_stability.phase_noise import compute_phase_noise_psd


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
    detrend_degree: int = 1,
) -> tuple[np.ndarray, np.ndarray]:

    # Compute L(f) for each tier independently via phase_noise module
    fast_offset_frequency, fast_phase_noise = compute_phase_noise_psd(
        fast_i, fast_q, fast_sample_rate_hz, fast_welch_nperseg, detrend_degree
    )
    slow_offset_frequency, slow_phase_noise = compute_phase_noise_psd(
        slow_i, slow_q, slow_sample_rate_hz, slow_welch_nperseg, detrend_degree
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
