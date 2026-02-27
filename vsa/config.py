from __future__ import annotations


# Build a minimal QM config for VSA (listen-only) operation.
#
# Defines one element ('sensor') with ONLY analog inputs (outputs in QM terms).
# No mixInputs, no singleInput, no mixers block — the OPX DACs are physically
# disconnected. Dummy 0.0 waveforms are included because QUA requires them
# for measurement pulse timing.
#
# Returns the config dict ready for QuantumMachinesManager.open_qm().
def build_vsa_config(
    sensor_intermediate_frequency_hz: float = 50e6,
    readout_length_ns: int = 10_000,
    time_of_flight_ns: int = 24,
    smearing_ns: int = 0,
    analog_input_offset_1: float = 0.0,
    analog_input_offset_2: float = 0.0,
    analog_input_gain_db: int = 0,
) -> dict:
    return {
        "version": 1,
        "controllers": {
            "con1": {
                "analog_outputs": {},
                "digital_outputs": {},
                "analog_inputs": {
                    1: {"offset": analog_input_offset_1, "gain_db": analog_input_gain_db},
                    2: {"offset": analog_input_offset_2, "gain_db": analog_input_gain_db},
                },
            },
        },
        "elements": {
            "sensor": {
                "intermediate_frequency": sensor_intermediate_frequency_hz,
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
                    "I": "zero_waveform",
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
    }
