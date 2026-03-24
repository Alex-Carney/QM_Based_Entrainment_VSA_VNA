from __future__ import annotations

import numpy as np
from scipy.signal import welch

from frequency_stability.phase_noise import extract_phase_residuals


# Shared Welch PSD helper. Both PM and AM call this — guarantees identical
# DSP parameters. Uses detrend=False (signals are already zero-mean),
# explicit window, and IEEE 1139 SSB convention (one-sided PSD / 2).
#
# Returns (offset_frequency_hz, dbc_per_hz).
def compute_psd_dbc_per_hz(
    signal: np.ndarray,
    sample_rate_hz: float,
    welch_nperseg: int,
    welch_window: str = "hann",
) -> tuple[np.ndarray, np.ndarray]:
    offset_frequency_hz, psd_one_sided = welch(
        signal,
        fs=sample_rate_hz,
        nperseg=welch_nperseg,
        window=welch_window,
        detrend="constant",
        return_onesided=True,
    )

    # Skip DC bin to avoid log10(0)
    valid_bins = offset_frequency_hz > 0
    offset_frequency_hz = offset_frequency_hz[valid_bins]
    psd_one_sided = psd_one_sided[valid_bins]

    # IEEE 1139 SSB: L(f) or M(f) = 10*log10(S_one_sided / 2)
    dbc_per_hz = 10.0 * np.log10(psd_one_sided / 2.0)

    return offset_frequency_hz, dbc_per_hz


# Generic PSD stitching. Takes pre-computed per-tier PSD arrays (in dBc/Hz)
# and concatenates at a crossover frequency. Works for both PM L(f) and
# AM M(f) — the function doesn't know or care about signal type.
#
# The label parameter customizes the overlap validation warning message.
#
# Returns (stitched_frequency_hz, stitched_dbc_per_hz).
def stitch_psd(
    slow_frequency_hz: np.ndarray,
    slow_dbc_per_hz: np.ndarray,
    fast_frequency_hz: np.ndarray,
    fast_dbc_per_hz: np.ndarray,
    crossover_frequency_hz: float = 10_000.0,
    overlap_tolerance_db: float = 3.0,
    label: str = "PSD",
) -> tuple[np.ndarray, np.ndarray]:

    # Validate overlap region
    _validate_overlap(
        fast_frequency_hz, fast_dbc_per_hz,
        slow_frequency_hz, slow_dbc_per_hz,
        overlap_tolerance_db,
        label,
    )

    # Hard cut: fast tier at/above crossover, slow tier fills to first fast bin
    fast_mask = fast_frequency_hz >= crossover_frequency_hz
    if np.any(fast_mask):
        first_fast_bin_hz = fast_frequency_hz[fast_mask][0]
        slow_mask = slow_frequency_hz < first_fast_bin_hz
    else:
        slow_mask = np.ones(len(slow_frequency_hz), dtype=bool)

    stitched_frequency_hz = np.concatenate([
        slow_frequency_hz[slow_mask],
        fast_frequency_hz[fast_mask],
    ])
    stitched_dbc_per_hz = np.concatenate([
        slow_dbc_per_hz[slow_mask],
        fast_dbc_per_hz[fast_mask],
    ])

    return stitched_frequency_hz, stitched_dbc_per_hz


# Legacy convenience wrapper — keeps the old I/Q signature for backward
# compatibility with vsa/vsa.py. New code should use extract_pm_and_am()
# + compute_psd_dbc_per_hz() + stitch_psd() directly.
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
    welch_window: str = "hann",
) -> tuple[np.ndarray, np.ndarray]:
    # NOTE: This is a legacy convenience wrapper. New code should use
    # extract_pm_and_am() + compute_psd_dbc_per_hz() + stitch_psd() directly.
    fast_residuals = extract_phase_residuals(
        fast_i, fast_q, fast_sample_rate_hz, detrend_degree
    )
    slow_residuals = extract_phase_residuals(
        slow_i, slow_q, slow_sample_rate_hz, detrend_degree
    )

    fast_freq, fast_dbc = compute_psd_dbc_per_hz(
        fast_residuals, fast_sample_rate_hz, fast_welch_nperseg, welch_window
    )
    slow_freq, slow_dbc = compute_psd_dbc_per_hz(
        slow_residuals, slow_sample_rate_hz, slow_welch_nperseg, welch_window
    )

    return stitch_psd(
        slow_freq, slow_dbc, fast_freq, fast_dbc,
        crossover_frequency_hz, overlap_tolerance_db, "Phase noise"
    )


# Check that the fast and slow PSDs agree in their overlap region.
# Prints a warning if the median difference exceeds tolerance_db.
def _validate_overlap(
    fast_offset_frequency: np.ndarray,
    fast_dbc_per_hz: np.ndarray,
    slow_offset_frequency: np.ndarray,
    slow_dbc_per_hz: np.ndarray,
    tolerance_db: float,
    label: str = "PSD",
) -> None:

    # Overlap region: strict intersection of the two frequency supports
    overlap_min = max(slow_offset_frequency[0], fast_offset_frequency[0])
    overlap_max = min(slow_offset_frequency[-1], fast_offset_frequency[-1])

    if overlap_min >= overlap_max:
        print(f"WARNING: No overlap region between fast and slow tiers — "
              f"cannot validate {label} consistency")
        return

    # Interpolate fast tier onto slow tier's grid in the overlap region
    slow_overlap_mask = (
        (slow_offset_frequency >= overlap_min)
        & (slow_offset_frequency <= overlap_max)
    )
    slow_overlap_frequencies = slow_offset_frequency[slow_overlap_mask]
    slow_overlap_values = slow_dbc_per_hz[slow_overlap_mask]

    if len(slow_overlap_frequencies) < 3:
        print(f"WARNING: Overlap region has fewer than 3 points — "
              f"skipping {label} validation")
        return

    fast_overlap_values = np.interp(
        slow_overlap_frequencies, fast_offset_frequency, fast_dbc_per_hz
    )

    median_difference_db = np.median(np.abs(fast_overlap_values - slow_overlap_values))

    if median_difference_db > tolerance_db:
        print(
            f"WARNING: {label} PSDs disagree by {median_difference_db:.1f} dB "
            f"(median) in overlap region [{overlap_min:.0f} Hz, {overlap_max:.0f} Hz]. "
            f"Tolerance is {tolerance_db:.1f} dB. Possible causes: "
            f"non-stationarity, calibration mismatch, or insufficient averaging."
        )
    else:
        print(
            f"{label} overlap validation passed: {median_difference_db:.1f} dB median "
            f"difference in [{overlap_min:.0f} Hz, {overlap_max:.0f} Hz]"
        )
