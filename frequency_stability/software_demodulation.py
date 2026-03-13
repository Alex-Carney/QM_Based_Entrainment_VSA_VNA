from __future__ import annotations

import numpy as np
from scipy.signal import decimate


# Demodulate a raw ADC capture from IF to baseband I/Q via software mixing.
#
# Takes a single real-valued ADC channel captured at adc_sample_rate_hz
# (typically 1 GSPS from OPX+), multiplies by cos/sin at the known IF
# frequency to produce baseband I and Q, then anti-alias filters and
# decimates to effective_sample_rate_hz.
#
# For large decimation factors (> 13), decimation is applied in stages
# to maintain filter quality. scipy.signal.decimate handles filter design
# internally (Chebyshev Type I IIR, good stopband rejection).
#
# Returns (i_decimated, q_decimated, effective_sample_interval_ns).
def demodulate_raw_adc(
    raw_adc: np.ndarray,
    if_frequency_hz: float,
    adc_sample_rate_hz: float = 1e9,
    effective_sample_rate_hz: float = 10e6,
) -> tuple[np.ndarray, np.ndarray, float]:

    # Build time axis at native ADC rate
    time_axis_seconds = np.arange(len(raw_adc)) / adc_sample_rate_hz

    # Mix down to baseband: multiply by cos/sin at IF frequency
    i_baseband = raw_adc * np.cos(2.0 * np.pi * if_frequency_hz * time_axis_seconds)
    q_baseband = raw_adc * np.sin(2.0 * np.pi * if_frequency_hz * time_axis_seconds)

    # Compute total decimation factor
    total_decimation_factor = int(adc_sample_rate_hz / effective_sample_rate_hz)
    assert total_decimation_factor >= 1, (
        f"effective_sample_rate_hz ({effective_sample_rate_hz}) must be "
        f"<= adc_sample_rate_hz ({adc_sample_rate_hz})"
    )

    # Apply decimation in stages if factor > 13
    # (scipy.signal.decimate recommends factors <= 13 per stage)
    i_decimated = _staged_decimate(i_baseband, total_decimation_factor)
    q_decimated = _staged_decimate(q_baseband, total_decimation_factor)

    effective_sample_interval_ns = 1e9 / effective_sample_rate_hz

    return i_decimated, q_decimated, effective_sample_interval_ns


# Apply scipy.signal.decimate in stages for large decimation factors.
# Factors the total decimation into stages of at most 13 each.
# Example: factor 100 = decimate by 10, then by 10 again.
def _staged_decimate(signal: np.ndarray, total_factor: int) -> np.ndarray:
    if total_factor <= 1:
        return signal

    # Factor into stages: find integer factors <= 13
    stages = _compute_decimation_stages(total_factor)
    result = signal
    for stage_factor in stages:
        result = decimate(result, stage_factor)
    return result


# Break a large decimation factor into a list of smaller factors (<= 13).
# Uses simple greedy factorization.
# Example: 100 → [10, 10], 200 → [10, 10, 2], 50 → [10, 5]
def _compute_decimation_stages(total_factor: int) -> list[int]:
    if total_factor <= 13:
        return [total_factor]

    stages = []
    remaining = total_factor
    while remaining > 13:
        # Find the largest factor <= 13
        for divisor in range(13, 1, -1):
            if remaining % divisor == 0:
                stages.append(divisor)
                remaining //= divisor
                break
        else:
            # No clean factor found — use the remaining value
            # This can happen for primes > 13; just use it directly
            stages.append(remaining)
            remaining = 1
    if remaining > 1:
        stages.append(remaining)
    return stages
