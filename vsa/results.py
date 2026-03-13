from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

import numpy as np


# Integration window types for VSA demodulation.
#
# The window shapes the integration weights applied during dual_demod,
# controlling the trade-off between frequency resolution and sidelobe
# suppression. ENBW = Equivalent Noise Bandwidth in bins.
#
# RECTANGULAR — ENBW 1.00
#   Best frequency resolution, worst sidelobes (-13 dB).
#   Use strictly for resolving tightly spaced mode splitting
#   (e.g., transmission peak degeneracies).
#
# HANN — ENBW 1.50
#   Good resolution, fast-rolling sidelobes (-31 dB).
#   The gold-standard default for general VSA sweeps and Allan deviation.
#
# BLACKMAN — ENBW 1.73
#   Fat main lobe, excellent sidelobes (-58 dB).
#   Use for high dynamic range — seeing tiny mixing products next to
#   massive pumps.
#
# FLATTOP — ENBW 3.77
#   Massively fat main lobe. Use strictly for perfect amplitude/power
#   calibration (no scallop loss).
class WindowType(Enum):
    RECTANGULAR = "rectangular"
    HANN = "hann"
    BLACKMAN = "blackman"
    FLATTOP = "flattop"


# Result of an emission frequency sweep (spectrum analyzer mode).
# Contains averaged I/Q data and derived power/phase across IF frequencies.
@dataclass
class EmissionSweepResult:

    # IF frequencies swept by the OPX NCO. Shape: [n_frequencies]
    if_frequency_axis_hz: np.ndarray

    # Absolute RF frequencies (LO + IF) for plotting. Shape: [n_frequencies]
    absolute_frequency_axis_hz: np.ndarray

    # Coherent mean of I quadrature across averages. Shape: [n_frequencies]
    i_averaged: np.ndarray

    # Coherent mean of Q quadrature across averages. Shape: [n_frequencies]
    q_averaged: np.ndarray

    # Incoherent average power in dBm. Shape: [n_frequencies]
    power_dbm_averaged: np.ndarray

    # Phase from averaged I/Q in radians. Shape: [n_frequencies]
    phase_radians_averaged: np.ndarray

    # Total wall-clock time for the acquisition
    elapsed_seconds: float


# Result of a gapless time-domain capture at a single IF frequency.
# Contains contiguous I/Q time series for Allan deviation analysis.
# The NCO runs freely (no phase resets) so phase history is preserved.
@dataclass
class GaplessTrackingResult:

    # Contiguous I quadrature time series. Shape: [n_samples]
    i_raw: np.ndarray

    # Contiguous Q quadrature time series. Shape: [n_samples]
    q_raw: np.ndarray

    # Time between consecutive samples in nanoseconds (= readout pulse length)
    sampling_interval_ns: int

    # The IF frequency the NCO was parked at during capture
    if_frequency_hz: float

    # Total wall-clock time for the acquisition
    elapsed_seconds: float


# Result of a raw ADC burst capture at the full 1 GSPS hardware rate.
# Contains unprocessed ADC samples for software demodulation in Python.
# The FPGA acts as a pure digitizer — no on-chip demodulation.
@dataclass
class RawADCBurstResult:

    # Raw ADC samples from analog input 1. Shape: [n_samples]
    adc_input_1: np.ndarray

    # Raw ADC samples from analog input 2. Shape: [n_samples]
    adc_input_2: np.ndarray

    # Native ADC sample interval in nanoseconds (1 ns at 1 GSPS)
    adc_sample_interval_ns: int

    # The IF frequency the NCO was parked at during capture
    if_frequency_hz: float

    # Total wall-clock time for the acquisition
    elapsed_seconds: float


# Result of a composite phase noise measurement (two-tier patching).
# Contains the stitched PSD plus both underlying tier results for inspection.
@dataclass
class CompositePhaseNoiseResult:

    # Offset frequency axis in Hz (stitched). Shape: [n_points]
    offset_frequency_hz: np.ndarray

    # Single-sideband phase noise L(f) in dBc/Hz. Shape: [n_points]
    phase_noise_dbc_per_hz: np.ndarray

    # The individual tier results, kept for inspection/debugging
    raw_adc_result: RawADCBurstResult
    gapless_result: GaplessTrackingResult

    # Total wall-clock time for both captures
    elapsed_seconds: float
