from __future__ import annotations

import numpy as np
from qualang_tools.config.integration_weights_tools import convert_integration_weights
from scipy.signal import windows

from vsa.results import WindowType


# Generate the integration weight array for a shaped (non-rectangular) window.
# Returns an array of length num_cycles (one weight per 4-ns clock cycle).
# Uses sym=False (periodic window) for spectral analysis.
def _generate_window_array(window_type: WindowType, num_cycles: int) -> np.ndarray:
    if window_type == WindowType.HANN:
        return windows.hann(num_cycles, sym=False)
    elif window_type == WindowType.BLACKMAN:
        return windows.blackman(num_cycles, sym=False)
    elif window_type == WindowType.FLATTOP:
        return windows.flattop(num_cycles, sym=False)
    else:
        raise ValueError(f"Unknown window type: {window_type}")


# Format a constant-value weight as a single compact tuple.
# For rectangular windows and zero cross-terms, one tuple covers the entire
# readout — avoids blowing up FPGA data memory with thousands of identical tuples.
def _constant_weight_tuple(value: float, readout_length_ns: int) -> list[tuple[float, int]]:
    return [(value, readout_length_ns)]


# Build a minimal QM config for VSA (listen-only) operation.
#
# Defines one element ('sensor') for passive RF sensing. The DACs are physically
# disconnected, but QM requires a singleInput mapping so the pulse waveforms
# have somewhere to go. We point it at an unused analog output with a 0.0
# waveform — nothing actually drives the DAC.
#
# Integration weights are shaped by the chosen window function to control
# the trade-off between frequency resolution and sidelobe suppression.
#
# Returns the config dict ready for QuantumMachinesManager.open_qm().
def build_vsa_config(
    sensor_intermediate_frequency_hz: float = 50e6,
    readout_length_ns: int = 50_000,
    burst_readout_length_ns: int = 1_000_000,
    window_type: WindowType = WindowType.HANN,
    time_of_flight_ns: int = 24,
    smearing_ns: int = 0,
    analog_input_offset_1: float = 0.0,
    analog_input_offset_2: float = 0.0,
    analog_input_gain_db: int = 0,
) -> dict:
    assert readout_length_ns % 4 == 0, (
        f"readout_length_ns = {readout_length_ns} must be a multiple of 4"
    )
    assert burst_readout_length_ns % 4 == 0, (
        f"burst_readout_length_ns = {burst_readout_length_ns} must be a multiple of 4"
    )

    num_cycles = int(readout_length_ns // 4)

    # Cross-terms are always zero — use compact single-tuple format
    zero_tuples = _constant_weight_tuple(0.0, readout_length_ns)

    # For rectangular: use compact single-tuple format (1 tuple vs 25,000).
    # For shaped windows: per-cycle tuples (each weight value is different).
    if window_type == WindowType.RECTANGULAR:
        cosine_weight_tuples = _constant_weight_tuple(1.0, readout_length_ns)
        sine_weight_tuples = _constant_weight_tuple(1.0, readout_length_ns)
        negative_sine_weight_tuples = _constant_weight_tuple(-1.0, readout_length_ns)
    else:
        window_array = _generate_window_array(window_type, num_cycles)
        # Compress shaped windows from ~25,000 per-cycle values down to ~100
        # tuples so they fit in FPGA data memory.  convert_integration_weights
        # groups consecutive identical values (after fixed-point rounding) and
        # then merges the nearest neighbours until len <= N.
        cosine_weight_tuples = convert_integration_weights(window_array.tolist())
        sine_weight_tuples = convert_integration_weights(window_array.tolist())
        negative_sine_weight_tuples = convert_integration_weights((-window_array).tolist())

    # Burst pulse uses rectangular weights regardless of window_type.
    # Raw ADC mode ignores them, but QM config schema requires the definition.
    burst_cosine_weight_tuples = _constant_weight_tuple(1.0, burst_readout_length_ns)
    burst_sine_weight_tuples = _constant_weight_tuple(1.0, burst_readout_length_ns)
    burst_negative_sine_weight_tuples = _constant_weight_tuple(-1.0, burst_readout_length_ns)
    burst_zero_tuples = _constant_weight_tuple(0.0, burst_readout_length_ns)

    return {
        "version": 1,
        "controllers": {
            "con1": {
                "analog_outputs": {
                    1: {"offset": 0.0},
                },
                "digital_outputs": {},
                "analog_inputs": {
                    1: {"offset": analog_input_offset_1, "gain_db": analog_input_gain_db},
                    2: {"offset": analog_input_offset_2, "gain_db": analog_input_gain_db},
                },
            },
        },
        "elements": {
            "sensor": {
                "singleInput": {
                    "port": ("con1", 1),
                },
                "intermediate_frequency": sensor_intermediate_frequency_hz,
                "operations": {
                    "readout": "readout_pulse",
                    "burst_readout": "burst_readout_pulse",
                },
                "outputs": {
                    "out1": ("con1", 1),
                    "out2": ("con1", 2),
                },
                "time_of_flight": time_of_flight_ns,
                "smearing": smearing_ns,
            },
        },
        "pulses": {
            "readout_pulse": {
                "operation": "measurement",
                "length": readout_length_ns,
                "waveforms": {
                    "single": "zero_waveform",
                },
                "integration_weights": {
                    "cos": "cosine_weights",
                    "sin": "sine_weights",
                    "minus_sin": "minus_sine_weights",
                },
                "digital_marker": "ON",
            },
            "burst_readout_pulse": {
                "operation": "measurement",
                "length": burst_readout_length_ns,
                "waveforms": {
                    "single": "zero_waveform",
                },
                "integration_weights": {
                    "cos": "burst_cosine_weights",
                    "sin": "burst_sine_weights",
                    "minus_sin": "burst_minus_sine_weights",
                },
                "digital_marker": "ON",
            },
        },
        "waveforms": {
            "zero_waveform": {"type": "constant", "sample": 0.0},
        },
        "digital_waveforms": {
            "ON": {"samples": [(1, 0)]},
        },
        "integration_weights": {
            "cosine_weights": {
                "cosine": cosine_weight_tuples,
                "sine": zero_tuples,
            },
            "sine_weights": {
                "cosine": zero_tuples,
                "sine": sine_weight_tuples,
            },
            "minus_sine_weights": {
                "cosine": zero_tuples,
                "sine": negative_sine_weight_tuples,
            },
            "burst_cosine_weights": {
                "cosine": burst_cosine_weight_tuples,
                "sine": burst_zero_tuples,
            },
            "burst_sine_weights": {
                "cosine": burst_zero_tuples,
                "sine": burst_sine_weight_tuples,
            },
            "burst_minus_sine_weights": {
                "cosine": burst_zero_tuples,
                "sine": burst_negative_sine_weight_tuples,
            },
        },
    }
