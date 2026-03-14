# ENTRAINMENT_uv — Project Guide

IMPORTANT - I don't want testing code. NO TESTING CODE. This is not a traditional software project. This is just python scripts for a lab hardware 
setup. NO TESTING CODE.

## !!! SIMPLICITY MANDATE — READ THIS FIRST !!!

**This is a ROOM-TEMPERATURE RF/MICROWAVE ENGINEERING project, NOT quantum computing.**
Think like an RF engineer, not a quantum physicist.

**No** pulse shaping. **No** DRAG. **No** Rabi. **No** Ramsey. **No** T1/T2. **No** qubit state prep.
**No** complicated timing configurations. **No** over-engineered error handling.

The vast documentation I am providing is to help you make things **SIMPLER** by knowing what
to ignore — not to go down rabbit holes or introduce unnecessary complexity.

**Rules for all code:**
1. **NEVER use shorthand variable names.** Write `_device` not `_dev`. Write `frequency` not `freq`.
   Write `amplitude` not `amp`. Write `measurement` not `meas`. LONG, DESCRIPTIVE names ALWAYS.
2. **ALL imports at the TOP of the file.** No lazy imports, no imports inside `__init__`, no imports
   inside functions. If a dependency is broken, it should fail immediately on import, not mid-runtime.
3. **Use `#` comments, not docstrings (`"""`).** For field/attribute descriptions, put the `#` comment
   ABOVE the field, not below it.
4. **Interfaces get `I` prefix or `Interface` suffix.** If it's a protocol/ABC/interface, name it
   `ILocalOscillator` or `LocalOscillatorInterface`. Not negotiable.
3. Write the **simplest, most human-readable** QUA code possible
2. Use **constant waveforms** unless there's a specific reason for arbitrary ones
3. Use **qualang_tools helpers** (loops, units, fetching_tool) — they exist to simplify things
4. Default to **`demod.full`** or **`dual_demod.full`** — don't use sliced/accumulated/moving_window unless asked
5. Use **`from_array()`** or **`qua_linspace()`** for frequency sweeps — don't hand-roll loop math
6. Use **simple `stream.buffer(N).average().save()`** patterns — don't build complex pipelines
7. Every QUA program REQUIRES a configuration dict — never forget this
8. If you think something complex is needed (time-of-flight tuning, output filters, etc.), **ask first** — don't bake it in
9. Prefer fewer lines of code over "proper" abstractions
10. Comments should explain the **physics/engineering intent**, not the QUA syntax

---

## Project Overview
Room-temperature RF/microwave spectroscopy and VNA-like measurements using QM OPX+ controller.
The OPX is used as a programmable RF instrument — frequency sweeps, S-parameter measurements,
phase/amplitude spectroscopy. Think "software-defined VNA", not "quantum computer".

**This is a STEPPED-CW VNA, NOT an FFT-based spectrum analyzer.**
At each frequency point the OPX: (1) sets its internal LO, (2) plays a continuous-wave tone,
(3) demodulates I and Q at that frequency. There is NO time-domain binning and NO FFT.
Therefore **frequency_step_hz is purely sweep grid density** — it has ZERO connection to
readout time. Readout time (integration length) is set once in the QM config and controls
how long you integrate at each point (more time = more averaging = less noise).
**Never derive readout time from frequency step or vice versa.**

## Tech Stack
- **Python 3.11** managed with **uv** (`uv sync --prerelease=allow`)
- **QM core**: `qm-qua==1.2.3`, `qualang-tools[datahandler,interplot]>=0.21.0`
- **Instruments**: `qcodes`, `pyserial`, `python-usbtmc`, `python-vxi11`, `pyusb`
- **Analysis**: `scipy`, `numpy`, `pandas`, `lmfit`, `allantools`, `duckdb`
- **Viz**: `matplotlib`, `pyqt5`
- **Units**: `pint`
- **Platform**: Windows 64-bit AMD64

---

## QUA Language Quick Reference
QUA is a real-time DSL embedded in Python. Code inside `with program() as prog:` compiles to OPX FPGA.

### Standard Imports
```python
from qm.qua import *
from qm import QuantumMachinesManager
from qualang_tools.loops import from_array, qua_linspace
from qualang_tools.results import fetching_tool, progress_counter
from qualang_tools.units import unit
import numpy as np
```

### Canonical Pattern for a Frequency Sweep
This is the bread-and-butter pattern. Most experiments are variations of this:

```python
u = unit(coerce_to_integer=True)

# Sweep parameters
f_min = 100 * u.MHz
f_max = 200 * u.MHz
df = 100 * u.kHz
n_avg = 1000
frequencies = np.arange(f_min, f_max + 0.1, df)

with program() as freq_sweep:
    n = declare(int)
    f = declare(int)
    I = declare(fixed)
    Q = declare(fixed)
    I_st = declare_stream()
    Q_st = declare_stream()
    n_st = declare_stream()

    with for_(n, 0, n < n_avg, n + 1):
        with for_(*from_array(f, frequencies)):
            update_frequency("resonator", f)
            measure("readout", "resonator", None,
                    dual_demod.full("cos", "sin", I),
                    dual_demod.full("minus_sin", "cos", Q))
            wait(1000)  # 4us between points, adjust as needed
            save(I, I_st)
            save(Q, Q_st)
        save(n, n_st)

    with stream_processing():
        I_st.buffer(len(frequencies)).average().save("I")
        Q_st.buffer(len(frequencies)).average().save("Q")
        n_st.save("iteration")

# Execute and fetch
qmm = QuantumMachinesManager()
qm = qmm.open_qm(config)
job = qm.execute(freq_sweep)

results = fetching_tool(job, ["I", "Q", "iteration"], mode="live")
while results.is_processing():
    I, Q, iteration = results.fetch_all()
    progress_counter(iteration, n_avg, start_time=results.get_start_time())
    # plot live if desired

# Convert to physical units
S = u.demod2volts(I + 1j * Q, readout_len)
amplitude = np.abs(S)
phase = np.angle(S)
```

### Variable Types
- `int` — 32-bit signed integer (use for frequencies in Hz, loop counters)
- `fixed` — 4.28 fixed-point, range [-8, 8) (use for I/Q demod results, amplitudes)
- `bool` — True/False

### Key QUA Statements
| Statement | Usage |
|-----------|-------|
| `declare(type)` | Declare variable or array |
| `assign(var, expr)` | Set variable value |
| `play(op, element)` | Send pulse to element |
| `measure(op, el, stream, demod...)` | Measure with demodulation |
| `wait(cycles, element)` | Wait N clock cycles (4ns each) |
| `align(*elements)` | Sync elements before continuing |
| `save(var, stream)` | Save to output stream |
| `for_(var, init, cond, update)` | Real-time for loop |
| `if_(cond)` / `elif_()` / `else_()` | Branching |
| `update_frequency(el, freq)` | Change element IF in real-time |
| `declare_stream()` | Declare output stream |

### Config Structure (Python dict)
Every QUA program requires a config. This is non-negotiable.

```python
config = {
    'version': 1,
    'controllers': {
        'con1': {
            'type': 'opx1',
            'analog_outputs': {
                1: {'offset': 0.0},  # I output
                2: {'offset': 0.0},  # Q output
            },
            'digital_outputs': {
                1: {},
            },
            'analog_inputs': {
                1: {'offset': 0.0},  # I input
                2: {'offset': 0.0},  # Q input
            },
        },
    },
    'elements': {
        'resonator': {
            'mixInputs': {
                'I': ('con1', 1),
                'Q': ('con1', 2),
                'lo_frequency': 5e9,       # LO freq in Hz
                'mixer': 'mixer_res',
            },
            'intermediate_frequency': 50e6,  # IF in Hz
            'operations': {
                'readout': 'readout_pulse',
            },
            'outputs': {
                'out1': ('con1', 1),
                'out2': ('con1', 2),
            },
            'time_of_flight': 180,  # ns, minimum value
            'smearing': 0,
        },
    },
    'pulses': {
        'readout_pulse': {
            'operation': 'measurement',
            'length': 1000,  # ns, must be divisible by 4
            'waveforms': {
                'I': 'const_wf',
                'Q': 'zero_wf',
            },
            'integration_weights': {
                'cos': 'cosine_weights',
                'sin': 'sine_weights',
                'minus_sin': 'minus_sine_weights',
            },
            'digital_marker': 'ON',
        },
    },
    'waveforms': {
        'const_wf': {'type': 'constant', 'sample': 0.2},
        'zero_wf': {'type': 'constant', 'sample': 0.0},
    },
    'digital_waveforms': {
        'ON': {'samples': [(1, 0)]},  # high for entire pulse
    },
    'integration_weights': {
        'cosine_weights': {
            'cosine': [(1.0, 1000)],
            'sine': [(0.0, 1000)],
        },
        'sine_weights': {
            'cosine': [(0.0, 1000)],
            'sine': [(1.0, 1000)],
        },
        'minus_sine_weights': {
            'cosine': [(0.0, 1000)],
            'sine': [(-1.0, 1000)],
        },
    },
    'mixers': {
        'mixer_res': [
            {'intermediate_frequency': 50e6, 'lo_frequency': 5e9,
             'correction': [1.0, 0.0, 0.0, 1.0]},
        ],
    },
}
```

### Measurement / Demodulation (use the simple ones)
```python
# Single output — use demod.full
measure("readout", "resonator", None,
        demod.full("cos", I, "out1"),
        demod.full("sin", Q, "out1"))

# Dual output (two ADC inputs) — use dual_demod.full
measure("readout", "resonator", None,
        dual_demod.full("cos", "out1", "sin", "out2", I),
        dual_demod.full("minus_sin", "out1", "cos", "out2", Q))

# Raw ADC trace (for debugging / checking signals)
adc_st = declare_stream(adc_trace=True)
measure("readout", "resonator", adc_st)
# in stream_processing: adc_st.input1().save("raw")
```

### Stream Processing (keep it simple)
```python
with stream_processing():
    # 1D sweep with averaging
    I_st.buffer(n_points).average().save("I")

    # 2D sweep (outer x inner) with averaging
    I_st.buffer(n_inner).buffer(n_outer).average().save("I")

    # No averaging, save everything
    I_st.save_all("I_raw")

    # Running average (for live plotting, overwrites each time)
    I_st.buffer(n_points).average().save("I")
```
Fetch: `job.result_handles.get("I").fetch_all(flat_struct=True)`

### Timing Rules (the simple version)
1. Pulses on **different elements** execute **in parallel**
2. Pulses on **same element** execute **sequentially**
3. `align("el1", "el2")` — wait until both are done, then continue
4. `wait(N)` — wait N clock cycles (1 cycle = 4ns). `wait(250)` = 1 microsecond
5. Loops implicitly align all elements that appear inside them

---

## qualang_tools — Helper Libraries

### Units (`qualang_tools.units`)
```python
from qualang_tools.units import unit
u = unit(coerce_to_integer=True)

freq = 6.5 * u.GHz        # → integer Hz for config
readout_len = 5 * u.us     # → 5000 ns

# Data conversion
I_volts = u.demod2volts(I_data, readout_len)
power_dbm = u.volts2dBm(V_peak, Z=50)
V_peak = u.dBm2volts(power_dbm, Z=50)
raw_volts = u.raw2volts(raw_adc_data)
```

### Loops (`qualang_tools.loops`)
```python
from qualang_tools.loops import from_array, qua_linspace, qua_logspace

# Best: pre-define array in Python, loop over it in QUA
freqs = np.arange(100e6, 200e6, 0.1e6)
with for_(*from_array(f, freqs)):
    update_frequency("resonator", f)

# Or generate in QUA directly
with for_(*qua_linspace(f, 100e6, 200e6, 101)):
    ...
with for_(*qua_logspace(f, 1e6, 1e9, 50)):
    ...
```

### Results (`qualang_tools.results`)
```python
from qualang_tools.results import fetching_tool, progress_counter

# Live fetching with progress
results = fetching_tool(job, ["I", "Q", "iteration"], mode="live")
while results.is_processing():
    I, Q, iteration = results.fetch_all()
    progress_counter(iteration, n_avg, start_time=results.get_start_time())

# Or just wait for everything
results = fetching_tool(job, ["I", "Q"], mode="wait_for_all")
I, Q = results.fetch_all()
```

### Config Helpers (`qualang_tools.config`)
```python
from qualang_tools.config.helper_tools import QuaConfig

conf = QuaConfig(config)
conf.add_control_operation_single("element", "new_pulse", wf_samples)
conf.update_op_amp("element", "readout", 0.3)
```

### VNA Mode (`qualang_tools.control_panel.vna`) — VERY RELEVANT
qualang_tools has a built-in VNA class for S-parameter measurements:
```python
from qualang_tools.control_panel import VNA

vna = VNA(config, element="resonator", operation="readout")
vna.add_IR_mixer("S11", outputs="out1", int_weights=["Wc", "Ws"])

freq_sweep = {"f_min": 10e6, "f_max": 150e6, "step": 0.01e6}
vna.run_all(freq_sweep, n_avg=1000)
vna.plot_all()

# Access results
freqs = vna.results["S11"]["f"]
S11 = vna.results["S11"]["S"]
phase = vna.results["S11"]["phase"]
```

### Plotting (`qualang_tools.plot`)
```python
from qualang_tools.plot import plot_demodulated_data_1d, plot_demodulated_data_2d

# 1D: amplitude + phase vs frequency
plot_demodulated_data_1d(freqs_MHz, I, Q, "Frequency [MHz]",
                         "S11", amp_and_phase=True)

# 2D heatmap
plot_demodulated_data_2d(x, y, I_2d, Q_2d, "X", "Y",
                         "2D Sweep", amp_and_phase=True)
```

### Long Wait (`qualang_tools.macros`)
```python
from qualang_tools.macros import long_wait
long_wait(30 * u.s)  # wait 30 seconds (bypasses QUA's max wait limit)
```

---

## Common Gotchas
- Pulse `length` must be divisible by 4 (in ns)
- `fixed` type overflows **silently** at +/-8
- `amp()` range: [-2, 2-2^-16] — clips silently
- Integration weights have 4ns resolution
- `time_of_flight` must be >= 180 ns for elements with outputs
- Boolean ops use `&` `|` `~`, NOT Python `and`/`or`/`not`
- Wrap boolean sub-expressions in parentheses: `(a > b) & (c > d)`
- Division costs ~400ns overhead in real-time
- Waveform values for OPX+ must be in [-0.5, 0.5] volts
- Digital waveform `(1, 0)` means "high for the rest of the pulse"
- **Always define a digital_marker on measurement pulses** if you want raw ADC data
- `wait()` argument is in **clock cycles** (4ns each), not nanoseconds

---

## Reference Documentation
Full QM docs (20k lines) in `refs/qm_docs_complete.md` — grep/read on demand.
See memory file `qm_docs_index.md` for line-number section index.

### refs/ directory
- `refs/qm_docs_complete.md` — Complete QM documentation (20k lines)
- `refs/py-qua-tools/` — qualang_tools source code
  - `qualang_tools/loops/loops.py` — from_array, qua_linspace, qua_logspace
  - `qualang_tools/units/units.py` — unit class, demod2volts, volts2dBm
  - `qualang_tools/results/results.py` — fetching_tool, progress_counter
  - `qualang_tools/plot/plot.py` — plot_demodulated_data_1d/2d, Fit class
  - `qualang_tools/config/helper_tools.py` — QuaConfig
  - `qualang_tools/config/waveform_tools.py` — flattop waveforms (if ever needed)
  - `qualang_tools/config/integration_weights_tools.py` — weight conversion
  - `qualang_tools/control_panel/vna.py` — VNA class for S-parameter measurements
  - `qualang_tools/macros/long_wait.py` — long_wait()
- `refs/qua-libs/` — QM example programs
  - `Quantum-Control-Applications/Superconducting/Single-Fixed-Transmon/` — frequency sweep examples
    - `04a_resonator_spectroscopy.py` — canonical frequency sweep pattern
    - `06a_qubit_spectroscopy.py` — two-element drive+measure pattern
    - `configuration.py` — config template
