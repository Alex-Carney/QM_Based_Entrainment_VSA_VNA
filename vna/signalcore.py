from __future__ import annotations

import sys

if "S:\\fitzlab\\code\\QM_fitzlab\\instrument_drivers" not in sys.path:
    sys.path.append("S:\\fitzlab\\code\\QM_fitzlab\\instrument_drivers")
try:
    import sc5511a
    from sc5511a import SignalCore_SC5511A
except ImportError:
    print("Could not import SignalCore SC5511A driver. Check the hardware/vna module. Ensure that Jumbo is connected.")
    raise


# SignalCore SC5511A local oscillator implementing ILocalOscillator.
# Importing this file will fail immediately if sc5511a is not installed.
class SignalCoreLO:

    def __init__(self, serial_number: str):
        self._device = SignalCore_SC5511A("SC1", serial_number)

    def set_frequency(self, frequency_hz: float) -> None:
        self._device.set_frequency(frequency_hz)

    def set_power(self, power_dbm: float) -> None:
        self._device.set_level(power_dbm)

    def set_output(self, enabled: bool) -> None:
        self._device.set_output(1 if enabled else 0)

    # Close the hardware connection. NOT part of ILocalOscillator —
    # the VNA never calls this. Caller is responsible for cleanup.
    def close(self) -> None:
        self._device.close()
