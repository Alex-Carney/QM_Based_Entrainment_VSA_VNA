from __future__ import annotations


# Build a minimal QM config for VNA operation.
#
# Defines one element ('resonator') with mixed I/Q inputs on analog outputs 3/4,
# dual outputs on analog inputs 1/2, and a single constant-waveform measurement
# pulse called 'readout'.
#
# Returns the config dict ready for QuantumMachinesManager.open_qm().
def build_config(
    resonator_lo_frequency_hz: float = 6e9,
    resonator_if_frequency_hz: float = 0.0,
    readout_length_ns: int = 50_000,
    readout_amplitude: float = 1.0,
    time_of_flight_ns: int = 180,
    smearing_ns: int = 60,
    mixer_correction: tuple = (1.0, 0.0, 0.0, 1.0),
    analog_input_offset_1: float = 0.0,
    analog_input_offset_2: float = 0.0,
    analog_output_offset_i: float = 0.0,
    analog_output_offset_q: float = 0.0,
    analog_input_gain_db: int = 0,
) -> dict:
    return {
        "version": 1,
        "controllers": {
            "con1": {
                "analog_outputs": {
                    3: {"offset": analog_output_offset_i},
                    4: {"offset": analog_output_offset_q},
                },
                "digital_outputs": {},
                "analog_inputs": {
                    1: {"offset": analog_input_offset_1, "gain_db": analog_input_gain_db},
                    2: {"offset": analog_input_offset_2, "gain_db": analog_input_gain_db},
                },
            },
        },
        "elements": {
            "resonator": {
                "mixInputs": {
                    "I": ("con1", 3),
                    "Q": ("con1", 4),
                    "lo_frequency": resonator_lo_frequency_hz,
                    "mixer": "mixer_resonator",
                },
                "intermediate_frequency": resonator_if_frequency_hz,
                "operations": {
                    "readout": "readout_pulse",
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
                    "I": "readout_waveform",
                    "Q": "zero_waveform",
                },
                "integration_weights": {
                    "cos": "cosine_weights",
                    "sin": "sine_weights",
                    "minus_sin": "minus_sine_weights",
                },
                "digital_marker": "ON",
            },
        },
        "waveforms": {
            "readout_waveform": {"type": "constant", "sample": readout_amplitude},
            "zero_waveform": {"type": "constant", "sample": 0.0},
        },
        "digital_waveforms": {
            "ON": {"samples": [(1, 0)]},
        },
        "integration_weights": {
            "cosine_weights": {
                "cosine": [(1.0, readout_length_ns)],
                "sine": [(0.0, readout_length_ns)],
            },
            "sine_weights": {
                "cosine": [(0.0, readout_length_ns)],
                "sine": [(1.0, readout_length_ns)],
            },
            "minus_sine_weights": {
                "cosine": [(0.0, readout_length_ns)],
                "sine": [(-1.0, readout_length_ns)],
            },
        },
        "mixers": {
            "mixer_resonator": [
                {
                    "intermediate_frequency": resonator_if_frequency_hz,
                    "lo_frequency": resonator_lo_frequency_hz,
                    "correction": list(mixer_correction),
                },
            ],
        },
    }
