from __future__ import annotations

import sys
from dataclasses import dataclass
from enum import Enum

import numpy as np

from hardware.serial_numbers import (
    BLUE_ATTENUATOR_SERIAL,
    BLUE_PHASE_SHIFTER_SERIAL,
    CS580_RESOURCE,
    DRIVE_SWITCH_PORTS,
    DRIVE_SWITCH_SERIAL,
    DRIVERS_PATH,
    PINK_ATTENUATOR_SERIAL,
    PINK_PHASE_SHIFTER_SERIAL,
)

# Inject driver path early so Vaunix and SRS imports resolve
if DRIVERS_PATH not in sys.path:
    sys.path.append(DRIVERS_PATH)

from CS580 import CS580  # type: ignore
from LDA import Vaunix_LDA  # type: ignore
from LPS import Vaunix_LPS  # type: ignore
from microwave_switch import MicrowaveSwitchController  # type: ignore


# 3 measurement modes for the power-combined entrainment circuit.
# DRIVE_PINK / DRIVE_BLUE: route external drive into one oscillator loop
#   and suppress the other so it can't contaminate the combined output.
#   The driven loop is kept at full gain (LDA = 0 dB) so that its
#   self-oscillation is visible in transmission alongside the injected tone.
# BOTH_FREE_RUNNING: drive path terminated into 50 ohm, both loops at full
#   gain — both oscillators self-oscillating simultaneously into the combiner.
class MeasurementMode(Enum):
    DRIVE_PINK = "drive_pink"
    DRIVE_BLUE = "drive_blue"
    BOTH_FREE_RUNNING = "both_free_running"


# Pink oscillator analog setpoints — phase shifter + CS580 current.
# LDA is NOT in this dataclass. LDA state is owned by MeasurementMode /
# configure() and must not be touched by apply_pink_setpoints().
@dataclass
class PinkHardwareSetpoints:
    # Phase shifter setting in degrees
    phase_shifter_degrees: float = 290.0

    # CS580 current for magnetic field control in Amps.
    # Hardware limit: -20 mA to +20 mA.
    magnetic_field_current_amps: float = 15e-3

    def validate(self) -> None:
        assert -20e-3 <= self.magnetic_field_current_amps <= 20e-3, (
            f"CS580 current {self.magnetic_field_current_amps * 1e3:.2f} mA "
            f"is outside the safe range of -20 mA to +20 mA"
        )


# Blue oscillator analog setpoints — phase shifter only.
# Blue B field is set manually (no programmatic control).
# LDA is NOT in this dataclass. LDA state is owned by MeasurementMode /
# configure() and must not be touched by apply_blue_setpoints().
@dataclass
class BlueHardwareSetpoints:
    # Phase shifter setting in degrees
    phase_shifter_degrees: float = 221.0

    def validate(self) -> None:
        pass


# Central hardware controller for the entrainment experiment.
# Owns all Vaunix, SRS, and the drive switch. Call configure() with a
# MeasurementMode to set the drive switch + both LDAs. Call
# apply_*_setpoints() separately to program phase shifters and the
# current source.
class HardwareController:

    def __init__(self, working_frequency_hz: float = 6.5e9):
        # RF switch (drive only — readout and coupling switches no longer exist)
        self.switch_controller = MicrowaveSwitchController()

        # ── Pink oscillator devices ──
        self.pink_phase_shifter = Vaunix_LPS(
            "pink_phase_shifter", PINK_PHASE_SHIFTER_SERIAL,
            dll_path=DRIVERS_PATH, test_mode=False,
        )
        self.pink_attenuator = Vaunix_LDA(
            "pink_attenuator", PINK_ATTENUATOR_SERIAL,
            dll_path=DRIVERS_PATH, test_mode=False,
        )
        self.current_source = CS580("cs580", CS580_RESOURCE)

        # ── Blue oscillator devices ──
        self.blue_phase_shifter = Vaunix_LPS(
            "blue_phase_shifter", BLUE_PHASE_SHIFTER_SERIAL,
            dll_path=DRIVERS_PATH, test_mode=False,
        )
        self.blue_attenuator = Vaunix_LDA(
            "blue_attenuator", BLUE_ATTENUATOR_SERIAL,
            dll_path=DRIVERS_PATH, test_mode=False,
        )

        # Tell Vaunix devices what frequency band we're operating in
        for vaunix_device in [
            self.pink_phase_shifter,
            self.pink_attenuator,
            self.blue_phase_shifter,
            self.blue_attenuator,
        ]:
            vaunix_device.working_frequency(working_frequency_hz)

    # ── Switch helpers ──

    def set_drive_switch(self, port_name: str) -> None:
        port_number = DRIVE_SWITCH_PORTS[port_name.upper()]
        self.switch_controller.set_active_port(port_number, DRIVE_SWITCH_SERIAL)
        print(f"  Drive switch → {port_name.upper()} (port {port_number})")

    # ── Per-oscillator analog setpoint helpers ──
    # These program phase shifter + current source only. They do NOT touch
    # the LDA — LDA state is owned by configure() / MeasurementMode.
    # Safe to call in any order relative to configure().

    def apply_pink_setpoints(self, setpoints: PinkHardwareSetpoints) -> None:
        setpoints.validate()
        self.pink_phase_shifter.phase(np.deg2rad(setpoints.phase_shifter_degrees))
        self.current_source.current.set(setpoints.magnetic_field_current_amps)
        print(f"  Pink setpoints: phase={setpoints.phase_shifter_degrees:.1f} deg, "
              f"I={setpoints.magnetic_field_current_amps * 1e3:.2f} mA")

    def apply_blue_setpoints(self, setpoints: BlueHardwareSetpoints) -> None:
        setpoints.validate()
        self.blue_phase_shifter.phase(np.deg2rad(setpoints.phase_shifter_degrees))
        print(f"  Blue setpoints: phase={setpoints.phase_shifter_degrees:.1f} deg")

    # ── Loop-gain helpers (owned by configure()) ──

    def _kill_pink_loop_gain(self) -> None:
        self.pink_attenuator.attenuation(50.0)
        print("  Pink loop gain KILLED (LDA → 50 dB)")

    def _kill_blue_loop_gain(self) -> None:
        self.blue_attenuator.attenuation(50.0)
        print("  Blue loop gain KILLED (LDA → 50 dB)")

    def _full_gain_pink(self) -> None:
        self.pink_attenuator.attenuation(0.0)
        print("  Pink loop gain FULL (LDA → 0 dB)")

    def _full_gain_blue(self) -> None:
        self.blue_attenuator.attenuation(0.0)
        print("  Blue loop gain FULL (LDA → 0 dB)")

    # ── Main configuration entry point ──
    # Takes ONLY a mode. Touches only the drive switch and the two LDAs.
    # Does NOT touch phase shifters or the current source — those are
    # programmed via apply_*_setpoints() independently.

    def configure(self, mode: MeasurementMode) -> None:
        print(f"\nConfiguring hardware: {mode.value}")

        if mode == MeasurementMode.DRIVE_PINK:
            self.set_drive_switch("PINK")
            self._full_gain_pink()
            self._kill_blue_loop_gain()

        elif mode == MeasurementMode.DRIVE_BLUE:
            self.set_drive_switch("BLUE")
            self._full_gain_blue()
            self._kill_pink_loop_gain()

        elif mode == MeasurementMode.BOTH_FREE_RUNNING:
            self.set_drive_switch("TERMINATED")
            self._full_gain_pink()
            self._full_gain_blue()

        print(f"Hardware configured: {mode.value}\n")

    # ── Cleanup ──

    def close(self) -> None:
        try:
            self.current_source.close()
        except Exception:
            pass


__all__ = [
    "BlueHardwareSetpoints",
    "HardwareController",
    "MeasurementMode",
    "PinkHardwareSetpoints",
]
