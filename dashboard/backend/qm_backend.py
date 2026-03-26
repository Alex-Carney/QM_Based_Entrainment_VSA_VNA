from __future__ import annotations

import numpy as np
from qm import QuantumMachinesManager

from vna.signalcore import SignalCoreLO
from vsa import VectorSignalAnalyzer, build_vsa_config
from vsa.results import WindowType
from vsa.vsa import EmissionSweepSettings


# QM OPX+ implementation of IHardwareBackend.
# Wraps the existing VSA module for use by the WebSocket server.
# All methods are blocking — called via run_in_executor().
class QMBackend:

    def __init__(self):
        self._local_oscillator = None
        self._quantum_machines_manager = None
        self._quantum_machine = None
        self._vector_signal_analyzer = None
        self._config = None
        self._connected = False

    def connect(self, config: dict) -> None:
        lo_serial = config.get("lo_serial", "10002F1B")
        lo_power_dbm = config.get("lo_power_dbm", 21.0)
        qm_host = config.get("qm_host", "192.168.88.10")
        readout_length_ns = config.get("readout_length_ns", 1000)
        window_type_name = config.get("window_type", "HANN")
        window_type = WindowType[window_type_name]

        # Initialize LO
        self._local_oscillator = SignalCoreLO(lo_serial)
        self._local_oscillator.set_power(lo_power_dbm)
        self._local_oscillator.set_output(True)

        # Build VSA config and open QM
        self._config = build_vsa_config(
            readout_length_ns=readout_length_ns,
            window_type=window_type,
        )
        self._quantum_machines_manager = QuantumMachinesManager(host=qm_host)
        self._quantum_machine = self._quantum_machines_manager.open_qm(
            self._config
        )

        # Create VSA
        self._vector_signal_analyzer = VectorSignalAnalyzer(
            self._quantum_machine, self._local_oscillator, self._config
        )
        self._connected = True
        print(f"QMBackend connected: LO={lo_serial}, QM={qm_host}")

    def disconnect(self) -> None:
        if self._local_oscillator:
            self._local_oscillator.set_output(False)
            self._local_oscillator.close()
            self._local_oscillator = None
        if self._quantum_machines_manager:
            self._quantum_machines_manager = None
        self._quantum_machine = None
        self._vector_signal_analyzer = None
        self._config = None
        self._connected = False
        print("QMBackend disconnected")

    def run_emission_sweep(self, settings: dict) -> dict:
        if not self._connected:
            raise RuntimeError("Not connected — call connect() first")

        sweep_settings = EmissionSweepSettings(
            center_frequency_hz=settings["center_frequency_hz"],
            span_frequency_hz=settings["span_frequency_hz"],
            frequency_step_hz=settings.get("frequency_step_hz", 10e3),
            number_of_averages=settings.get("number_of_averages", 50),
        )

        # Validate before blocking the executor with hardware calls
        sweep_settings.validate()

        # Run the sweep (VSA sets the LO frequency internally)
        result = self._vector_signal_analyzer.emission_sweep(sweep_settings)

        # Return dict with numpy arrays (orjson serializes them)
        return {
            "frequency_hz": result.absolute_frequency_axis_hz,
            "power_dbm": result.power_dbm_averaged,
            "phase_radians": result.phase_radians_averaged,
            "elapsed_seconds": result.elapsed_seconds,
        }

    def get_status(self) -> dict:
        # NOTE: Does NOT include "state" — that's the server's job.
        # Server merges: {**backend.get_status(), "state": server_state}
        return {
            "hardware_connected": self._connected,
        }
