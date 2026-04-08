from __future__ import annotations

# ── Vaunix driver DLL path ──
DRIVERS_PATH = "S:\\fitzlab\\code\\QM_fitzlab\\instrument_drivers"

# ── RF Switches (MicrowaveSwitchController) ──
# Drive switch routes external drive (e.g. OPX) to one of the two
# oscillator loops, or to a 50-ohm terminated port.
# The readout switch and coupling switch that existed in the old
# circuit have been removed — the two oscillator outputs are now
# power-combined directly into the measurement chain and there is
# no feedback-path coupling switch.
DRIVE_SWITCH_SERIAL = 35353
DRIVE_SWITCH_PORTS = {
    "TERMINATED": 1,
    "PINK": 3,
    "BLUE": 4,
}

# ── Pink Oscillator Vaunix Devices ──
PINK_PHASE_SHIFTER_SERIAL = 35431   # LPS
PINK_ATTENUATOR_SERIAL = 34907      # LDA (digital, loop attenuation)

# ── Blue Oscillator Vaunix Devices ──
BLUE_PHASE_SHIFTER_SERIAL = 35040   # LPS
BLUE_ATTENUATOR_SERIAL = 28577      # LDA (digital, loop attenuation)

# ── Current Source (SRS CS580) — pink oscillator magnetic field ──
CS580_RESOURCE = "ASRL4::INSTR"

# ── SignalCore LO serial numbers ──
READOUT_LO_SERIAL = "10002F1B"
DUT_LO_SERIAL = "10002F26"
