# Dashtool — Hardware Mode Selection GUI

**Date:** 2026-04-08
**Status:** Design approved, awaiting written-spec review

## Motivation

The V1/V2 dashboard experiment is scrapped — it was the wrong abstraction for how
this lab actually works. What's actually needed is a *tiny* GUI that lets the
operator flip between three hardware states without editing Python files.

At the same time, the underlying circuit has changed:
- **No more readout switch.** Pink and Blue oscillator outputs are now
  power-combined directly into the measurement chain.
- **No more coupling switch.** There is currently no cross-coupling path
  between the two oscillator loops.
- **Drive switch stays**, but gains a new port-1 = 50 Ω terminated position.

The old 4-mode `MeasurementMode` enum (PINK/BLUE × ISOLATED/COUPLED) no longer
reflects the circuit. This spec replaces that API with a 3-mode enum that
matches the new hardware, and wraps those 3 modes in a PyQt5 window with 3
buttons.

## Scope — What This Is / Isn't

**In scope:**
- Delete the `dashboard/` directory entirely.
- Rewrite `hardware/serial_numbers.py` and `hardware/controller.py` to match
  the new circuit.
- Simplify `260323_Oscillator_Capture_v2/set_hardware_mode.py` to the new API.
- Migrate `260323_Oscillator_Capture_v2/run_composite_psd.py` and
  `260323_Oscillator_Capture_v2/collect_all_modes.py` to the new API. These
  are capture scripts that depend on `MeasurementMode.readout_target` and the
  old `configure()` signature and would otherwise break. Migration is
  API-level only — no attempt to redesign the underlying experiments for the
  new power-combined circuit (that's follow-up work).
- Build `dashtool.py` — a single-file PyQt5 window with 3 buttons.

**Out of scope:**
- Any kind of live status display, mode indicator, or logging in the GUI.
- Configurable phase shifter / current source from the GUI.
- Async execution of button presses (they're fast enough to block the UI).
- A proper multi-mode dashboard (that was the scrapped experiment).
- Any changes to `frequency_stability/`, `vsa/`, `vna/`.
- Scientific redesign of the capture scripts for the new circuit. The old
  `PINK_COUPLED` and `BLUE_COUPLED` modes had a feedback path between
  oscillators; that feedback path no longer exists, so a 1:1 semantic
  translation isn't possible. Migration collapses both to
  `BOTH_FREE_RUNNING` (labeled separately by center carrier in
  `collect_all_modes.py`).

## Hardware Map (New Circuit)

| Device              | Serial  | Notes                                                |
|---------------------|---------|------------------------------------------------------|
| Pink LPS            | 35431   | phase shifter                                        |
| Pink LDA            | 34907   | digital loop attenuator                              |
| Pink current source | CS580   | sets pink B field via ASRL4::INSTR                   |
| Blue LPS            | 35040   | phase shifter                                        |
| Blue LDA            | 28577   | digital loop attenuator                              |
| Blue B field        | —       | set manually (no programmatic control)               |
| Drive switch        | 35353   | port 1 = 50 Ω terminated, port 3 = PINK, port 4 = BLUE |

**Removed from the codebase:**
- `READOUT_SWITCH_SERIAL` / `READOUT_SWITCH_PORTS`
- `COUPLING_SWITCH_SERIAL` / `COUPLING_SWITCH_PORTS`
- All call sites of `set_readout_switch()` and `set_coupling()`

## The 3 Modes

| Mode                | Drive Switch    | Pink LDA | Blue LDA | Semantics                                                        |
|---------------------|-----------------|----------|----------|------------------------------------------------------------------|
| `DRIVE_PINK`        | port 3 (PINK)   | 0 dB     | 50 dB    | Pink free-running, Blue suppressed; external drive injectable into Pink path |
| `DRIVE_BLUE`        | port 4 (BLUE)   | 50 dB    | 0 dB     | Blue free-running, Pink suppressed; external drive injectable into Blue path |
| `BOTH_FREE_RUNNING` | port 1 (term.)  | 0 dB     | 0 dB     | Both oscillators at full loop gain, drive path terminated        |

**Operator intent for drive modes:** per explicit user confirmation, the
driven oscillator should *not* have its loop killed — the user wants to see
self-oscillation *in transmission* (injected tone modulates an already-oscillating
loop). The non-driven oscillator is killed so its output doesn't contaminate the
power-combined measurement.

## API Changes

### `hardware/serial_numbers.py`

Remove:
```python
READOUT_SWITCH_SERIAL = 34875
READOUT_SWITCH_PORTS = {"PINK": 4, "BLUE": 3}
COUPLING_SWITCH_SERIAL = 35095
COUPLING_SWITCH_PORTS = {"ON": 1, "OFF": 2}
```

Update:
```python
DRIVE_SWITCH_SERIAL = 35353
DRIVE_SWITCH_PORTS = {
    "TERMINATED": 1,
    "PINK": 3,
    "BLUE": 4,
}
```

Leave everything else (Vaunix serials, CS580 resource, LO serials,
`DRIVERS_PATH`) untouched.

### `hardware/controller.py`

**Enum:**
```python
class MeasurementMode(Enum):
    DRIVE_PINK = "drive_pink"
    DRIVE_BLUE = "drive_blue"
    BOTH_FREE_RUNNING = "both_free_running"
```

Drop the `.readout_target` / `.is_coupled` properties — no longer meaningful.

**`HardwareController.__init__`:** unchanged except for removing readout and
coupling switch construction. Still owns:
- `MicrowaveSwitchController` (used only for the drive switch now)
- Pink LPS, Pink LDA, Pink CS580
- Blue LPS, Blue LDA

**Methods to remove:**
- `set_readout_switch()`
- `set_coupling()`

**Methods to keep, unchanged in signature:**
- `set_drive_switch(port_name)` — now supports `"TERMINATED" | "PINK" | "BLUE"`
- `apply_pink_setpoints(PinkHardwareSetpoints)` — still available for scripts
  that want to program phase/current; **not called by `configure()`**
- `apply_blue_setpoints(BlueHardwareSetpoints)` — same
- `_kill_pink_loop_gain()` / `_kill_blue_loop_gain()` — still 50 dB

**Setpoint dataclass field shrink.** `digital_attenuation_db` is **removed**
from both `PinkHardwareSetpoints` and `BlueHardwareSetpoints`. The LDA is
now fully owned by `configure()` / `MeasurementMode`. The dataclasses shrink
to just "analog tuning" concerns:
- `PinkHardwareSetpoints`: `phase_shifter_degrees`, `magnetic_field_current_amps`
- `BlueHardwareSetpoints`: `phase_shifter_degrees`

This prevents the footgun of `apply_pink_setpoints()` silently re-enabling
pink's loop (default 0 dB) after a `configure(DRIVE_BLUE)` that killed it.
With LDA out of the setpoints, call ordering no longer matters: you can
call `apply_*_setpoints()` either before or after `configure()` without
clobbering loop-gain state.

**New helpers:**
- `_full_gain_pink()` — sets pink LDA to 0 dB
- `_full_gain_blue()` — sets blue LDA to 0 dB

**Rewritten `configure()`:**

```python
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
```

**Critical:** `configure()` no longer takes `pink_setpoints` / `blue_setpoints`
arguments. Phase shifters and the current source are left at whatever state
they were in — the operator programs those separately (or leaves them at
power-on defaults).

**`close()`:** unchanged. Still closes CS580 inside a try/except.

### `hardware/__init__.py`

Re-export the same four names. `PinkHardwareSetpoints` and
`BlueHardwareSetpoints` stay in the public surface for scripts that want
to program phase/current independently.

### `260323_Oscillator_Capture_v2/set_hardware_mode.py`

Rewritten, much shorter:

```python
from hardware import HardwareController, MeasurementMode

MODE = MeasurementMode.DRIVE_PINK
# MODE = MeasurementMode.DRIVE_BLUE
# MODE = MeasurementMode.BOTH_FREE_RUNNING

controller = HardwareController()
controller.configure(MODE)

print("\nHardware is configured. Check your spectrum analyzer.")
print("Press Enter to shut down and release hardware...")
input()

controller.close()
print("Hardware released.")
```

No more `PinkHardwareSetpoints` / `BlueHardwareSetpoints` imports or use in
this script. If the user wants to also program phase/current, they can add
explicit calls to `controller.apply_pink_setpoints(...)` /
`controller.apply_blue_setpoints(...)` after `configure()`.

## `dashtool.py` — Single-File PyQt5 GUI

**Location:** project root (`C:\...\ENTRAINMENT_uv\dashtool.py`).

**Launch:** `uv run python dashtool.py`

**Structure:**
```
┌────────────────────────────┐
│  Entrainment Dashtool      │
├────────────────────────────┤
│  [     Drive Pink      ]   │
│  [     Drive Blue      ]   │
│  [  Both Oscillators On ]  │
└────────────────────────────┘
```

Three `QPushButton` widgets stacked vertically in a `QVBoxLayout`. No status
label, no menu bar, no toolbar.

**Class sketch:**

```python
import sys
from PyQt5.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QPushButton, QMessageBox,
)

from hardware import HardwareController, MeasurementMode


class HardwareDashTool(QWidget):

    def __init__(self) -> None:
        super().__init__()
        self.hardware_controller = HardwareController()
        self._build_ui()

    def _build_ui(self) -> None:
        self.setWindowTitle("Entrainment Dashtool")

        drive_pink_button = QPushButton("Drive Pink")
        drive_pink_button.clicked.connect(self._on_drive_pink)

        drive_blue_button = QPushButton("Drive Blue")
        drive_blue_button.clicked.connect(self._on_drive_blue)

        both_oscillators_button = QPushButton("Both Oscillators On")
        both_oscillators_button.clicked.connect(self._on_both_oscillators)

        layout = QVBoxLayout()
        layout.addWidget(drive_pink_button)
        layout.addWidget(drive_blue_button)
        layout.addWidget(both_oscillators_button)
        self.setLayout(layout)

    def _apply_mode(self, mode: MeasurementMode) -> None:
        try:
            self.hardware_controller.configure(mode)
        except Exception as configure_error:
            QMessageBox.critical(
                self,
                "Hardware configuration failed",
                f"{configure_error}",
            )

    def _on_drive_pink(self) -> None:
        self._apply_mode(MeasurementMode.DRIVE_PINK)

    def _on_drive_blue(self) -> None:
        self._apply_mode(MeasurementMode.DRIVE_BLUE)

    def _on_both_oscillators(self) -> None:
        self._apply_mode(MeasurementMode.BOTH_FREE_RUNNING)

    def closeEvent(self, event) -> None:
        try:
            self.hardware_controller.close()
        except Exception:
            pass
        event.accept()


def main() -> None:
    app = QApplication(sys.argv)
    try:
        window = HardwareDashTool()
    except Exception as startup_error:
        QMessageBox.critical(
            None,
            "Hardware initialization failed",
            f"Could not open hardware devices:\n{startup_error}",
        )
        sys.exit(1)
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
```

**Lifecycle guarantees:**
- `HardwareController()` runs once, in `__init__`. If it raises, `main()` pops
  a critical dialog and exits with code 1 — no half-dead window.
- Each button press calls `configure(mode)` inside a try/except; on failure a
  `QMessageBox.critical` is shown but the window stays up so the operator can
  retry or try a different mode.
- `closeEvent` calls `controller.close()` so window-close releases hardware.
  The `close()` call is wrapped in try/except so a failing device doesn't
  prevent the window from closing.

## Deletion List

- `dashboard/` — entire directory (backend + frontend + `node_modules`)
- In `pyproject.toml` under `[tool.setuptools.packages.find]`: remove
  `"dashboard.backend*"` from the `include` list. Leave
  `"vna*"`, `"vsa*"`, `"frequency_stability*"`, `"hardware*"` in place.
- No changes to `dependencies` — `websockets` and `orjson` stay (they were
  added for the dashboard but are harmless to leave; removing is churn).

## Non-Goals / Explicit YAGNI

- **No active-mode highlighting on the buttons.** Operator just reads the
  terminal output from `configure()`'s `print()` calls if they want to know.
- **No keyboard shortcuts.**
- **No persistence of "last mode" across GUI restarts.**
- **No attempt to lock out the controller while a sweep is running elsewhere.**
  The existing convention (one process owns hardware at a time) stands.
- **No tests.** Per project-level CLAUDE.md mandate.

## Open Risks

1. **Drive switch port 1 behavior.** Verified in spec that the
   `MicrowaveSwitchController` accepts port 1 as a valid position on this
   physical switch. If the switch is actually a 5-port SP4T where port 1 is
   common, port numbering may need verification against the driver. The user
   is expected to have confirmed this from lab docs before we build.
2. **CS580 is still held by the controller** even in `DRIVE_*` modes where
   pink's field doesn't matter. This is intentional — the controller always
   holds the full device tree so that `apply_pink_setpoints()` remains
   available to scripts that import `HardwareController` and also to
   keep construction logic uniform. If CS580 init fails, the GUI won't come
   up — that is the correct failure mode.

## Success Criteria

1. `dashboard/` is gone from the repo.
2. `uv run python dashtool.py` launches a window with 3 buttons.
3. Pressing any button changes the drive switch position and both LDA values
   consistent with the mode table above. Verified on a spectrum analyzer by
   the user.
4. Closing the window releases the drive switch and Vaunix devices cleanly
   (another script can `HardwareController()` immediately afterward).
5. `260323_Oscillator_Capture_v2/set_hardware_mode.py` still works — a
   script-first operator has not lost any ability they had before.
