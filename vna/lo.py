from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class ILocalOscillator(Protocol):
    """Interface for any local oscillator source.

    Any object implementing these three methods can be used as the LO
    for the VectorNetworkAnalyzer. The VNA will never call close() or
    manage the lifecycle of the LO.
    """

    def set_frequency(self, frequency_hz: float) -> None: ...
    def set_power(self, power_dbm: float) -> None: ...
    def set_output(self, enabled: bool) -> None: ...


class SignalCoreLO:
    """SignalCore SC5511A local oscillator implementing ILocalOscillator.

    The sc5511a driver is imported lazily so this module can be imported
    even when the hardware driver is not installed.
    """

    def __init__(self, serial_number: str):
        from sc5511a import SignalCore_SC5511A

        self._device = SignalCore_SC5511A("SC1", serial_number)

    def set_frequency(self, frequency_hz: float) -> None:
        self._device.set_frequency(frequency_hz)

    def set_power(self, power_dbm: float) -> None:
        self._device.set_level(power_dbm)

    def set_output(self, enabled: bool) -> None:
        self._device.set_output(1 if enabled else 0)

    def close(self) -> None:
        """Close the hardware connection. NOT part of ILocalOscillator —
        the VNA never calls this. Caller is responsible for cleanup."""
        self._device.close()
