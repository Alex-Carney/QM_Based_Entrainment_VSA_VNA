from __future__ import annotations

from dataclasses import dataclass

import numpy as np


# Full result of a VNA acquisition: power × averages × frequency.
# For a simple frequency sweep (no power list), n_powers=1.
# For a homodyne measurement (span=0), n_frequencies=1.
@dataclass
class PowerFrequencySweep:

    # Amplitude scale factors in dB relative to config readout_amplitude.
    # 0 dB = full amplitude. Shape: [n_powers]
    power_axis_dbm: np.ndarray

    # Absolute RF frequencies in Hz. Shape: [n_frequencies]
    frequency_axis_hz: np.ndarray

    # Raw I quadrature. Shape: [n_powers, n_averages, n_frequencies]
    i_raw: np.ndarray

    # Raw Q quadrature. Shape: [n_powers, n_averages, n_frequencies]
    q_raw: np.ndarray

    # Power in dBm for every single trace. Shape: [n_powers, n_averages, n_frequencies]
    power_dbm_per_trace: np.ndarray

    # Unwrapped, detrended phase for every single trace. Shape: [n_powers, n_averages, n_frequencies]
    phase_radians_per_trace: np.ndarray

    # Incoherent average power in dBm. Shape: [n_powers, n_frequencies]
    power_dbm_averaged: np.ndarray

    # Averaged phase in radians. Shape: [n_powers, n_frequencies]
    phase_radians_averaged: np.ndarray

    # Total wall-clock time for the acquisition
    elapsed_seconds: float

    # Approximate time per single averaging pass
    sampling_time_per_average: float

    # Get all averages at one power level (a FrequencyTraceSet).
    # Returns dict with keys: i, q, power_dbm, phase_radians.
    # Each has shape [n_averages, n_frequencies].
    def frequency_trace_set(self, power_index: int = 0) -> dict:
        return {
            "i": self.i_raw[power_index],
            "q": self.q_raw[power_index],
            "power_dbm": self.power_dbm_per_trace[power_index],
            "phase_radians": self.phase_radians_per_trace[power_index],
        }

    # Get the averaged trace at one power level.
    # Returns dict with keys: power_dbm, phase_radians.
    # Each has shape [n_frequencies].
    def averaged_trace(self, power_index: int = 0) -> dict:
        return {
            "power_dbm": self.power_dbm_averaged[power_index],
            "phase_radians": self.phase_radians_averaged[power_index],
        }

    # Get all powers and averages at one frequency (a homodyne trace set).
    # Returns dict with keys: i, q, power_dbm, phase_radians.
    # Each has shape [n_powers, n_averages].
    def homodyne_trace_set(self, frequency_index: int = 0) -> dict:
        return {
            "i": self.i_raw[:, :, frequency_index],
            "q": self.q_raw[:, :, frequency_index],
            "power_dbm": self.power_dbm_per_trace[:, :, frequency_index],
            "phase_radians": self.phase_radians_per_trace[:, :, frequency_index],
        }


# Raw ADC trace result from a single-frequency measurement.
# Used to inspect signal levels, check for saturation, and measure DC offsets.
@dataclass
class RawADCResult:

    # Averaged raw ADC trace in volts for input 1 (I). Shape: [n_samples]
    adc_input_1_averaged: np.ndarray

    # Averaged raw ADC trace in volts for input 2 (Q). Shape: [n_samples]
    adc_input_2_averaged: np.ndarray

    # Last single-run raw ADC trace in volts for input 1. Shape: [n_samples]
    adc_input_1_single_run: np.ndarray

    # Last single-run raw ADC trace in volts for input 2. Shape: [n_samples]
    adc_input_2_single_run: np.ndarray

    # Time axis in nanoseconds (1 sample = 1 ns at 1 GSPS). Shape: [n_samples]
    time_axis_ns: np.ndarray

    # Total wall-clock time for the acquisition
    elapsed_seconds: float
