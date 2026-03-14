from __future__ import annotations

import numpy as np
import allantools


# Minimum overlapping samples required for a tau point to be trustworthy.
# Points with fewer overlapping averages are filtered out.
_DEFAULT_MIN_SAMPLES = 10


# Compute Overlapping Allan Deviation from phase residuals.
#
# Converts phase residuals (radians) to time error x(t) = phi / (2*pi*f_0),
# then delegates to allantools.oadev. Filters out statistically unreliable
# long-tau points where the number of overlapping pairs < min_samples.
#
# Returns (taus, allan_deviation, allan_deviation_error, sample_counts).
# All arrays are filtered — unreliable points are removed.
def compute_oadev(
    phase_residuals_radians: np.ndarray,
    sample_rate_hz: float,
    carrier_frequency_hz: float,
    min_samples: int = _DEFAULT_MIN_SAMPLES,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:

    # Convert phase (radians) to time error x(t) (seconds)
    time_error_seconds = phase_residuals_radians / (2.0 * np.pi * carrier_frequency_hz)

    # Compute OADEV using allantools
    taus_raw, allan_deviation_raw, allan_deviation_error_raw, sample_counts_raw = (
        allantools.oadev(
            time_error_seconds,
            rate=sample_rate_hz,
            data_type="phase",
            taus="decade",
        )
    )

    # Filter out unreliable long-tau points
    reliable_mask = sample_counts_raw >= min_samples
    taus = taus_raw[reliable_mask]
    allan_deviation = allan_deviation_raw[reliable_mask]
    allan_deviation_error = allan_deviation_error_raw[reliable_mask]
    sample_counts = sample_counts_raw[reliable_mask]

    removed_count = np.sum(~reliable_mask)
    if removed_count > 0:
        print(
            f"OADEV: removed {removed_count} tau points with fewer than "
            f"{min_samples} overlapping samples"
        )

    return taus, allan_deviation, allan_deviation_error, sample_counts
