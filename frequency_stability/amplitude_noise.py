from __future__ import annotations

import numpy as np
import allantools
from scipy.signal import welch


# Compute fractional amplitude fluctuations alpha(t) from raw I/Q data.
#
# alpha(t) = (A(t) - A_0) / A_0
# where A(t) = sqrt(I^2 + Q^2) and A_0 = mean(A(t)).
#
# alpha(t) is a dimensionless fractional deviation, analogous to fractional
# frequency deviation y(t). It measures how much the amplitude fluctuates
# relative to its mean value.
def compute_fractional_amplitude(
    i_raw: np.ndarray,
    q_raw: np.ndarray,
) -> np.ndarray:
    amplitude_volts = np.sqrt(i_raw ** 2 + q_raw ** 2)
    mean_amplitude = np.mean(amplitude_volts)
    fractional_amplitude = (amplitude_volts - mean_amplitude) / mean_amplitude
    return fractional_amplitude


# Compute AM noise M(f) in dBc/Hz from fractional amplitude fluctuations.
#
# M(f) = 10 * log10( S_alpha(f) / 2 )  per IEEE convention (single-sideband).
# Same convention as phase noise L(f): divide PSD by 2 for SSB.
#
# The DC bin (f=0) is excluded to avoid log10(0).
def compute_amplitude_noise_psd(
    alpha_t: np.ndarray,
    sample_rate_hz: float,
    welch_nperseg: int = 8192,
) -> tuple[np.ndarray, np.ndarray]:

    offset_frequency_hz, psd_amplitude = welch(
        alpha_t,
        fs=sample_rate_hz,
        nperseg=welch_nperseg,
        return_onesided=True,
    )

    # Skip DC bin
    valid_bins = offset_frequency_hz > 0
    offset_frequency_hz = offset_frequency_hz[valid_bins]
    psd_amplitude = psd_amplitude[valid_bins]

    # Convert to dBc/Hz (single-sideband)
    am_noise_dbc_per_hz = 10.0 * np.log10(psd_amplitude / 2.0)

    return offset_frequency_hz, am_noise_dbc_per_hz


# Compute Overlapping Allan Deviation for amplitude fluctuations.
#
# Uses allantools.oadev with data_type="freq" because alpha_t is already
# a dimensionless fractional quantity (like fractional frequency y(t)).
# Filters out unreliable long-tau points.
def compute_amplitude_oadev(
    alpha_t: np.ndarray,
    sample_rate_hz: float,
    min_samples: int = 10,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:

    taus_raw, allan_deviation_raw, allan_deviation_error_raw, sample_counts_raw = (
        allantools.oadev(
            alpha_t,
            rate=sample_rate_hz,
            data_type="freq",
            taus="decade",
        )
    )

    reliable_mask = sample_counts_raw >= min_samples
    taus = taus_raw[reliable_mask]
    allan_deviation = allan_deviation_raw[reliable_mask]
    allan_deviation_error = allan_deviation_error_raw[reliable_mask]
    sample_counts = sample_counts_raw[reliable_mask]

    removed_count = np.sum(~reliable_mask)
    if removed_count > 0:
        print(
            f"Amplitude OADEV: removed {removed_count} tau points with fewer "
            f"than {min_samples} overlapping samples"
        )

    return taus, allan_deviation, allan_deviation_error, sample_counts
