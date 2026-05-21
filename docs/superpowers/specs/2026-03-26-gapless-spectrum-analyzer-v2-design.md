# Gapless Spectrum Analyzer Dashboard V2 — Design Spec

**Date:** 2026-03-26
**Status:** Draft
**Scope:** Replaces V1 stepped-sweep dashboard with an FFT-based
real-time spectrum analyzer using raw ADC burst captures.

---

## Problem

V1 used `emission_sweep` (stepped-CW), which retunes the NCO at every
frequency point. This is painfully slow compared to a commercial SA.
The Signal Hound SA124B captures broadband, FFTs it, and displays the
spectrum in real time. We need the same approach.

---

## Architecture

Same three-process model as V1 — only the capture method changes.

```
┌──────────────────────────────────────────────────┐
│  Vue Frontend (Vite, port 5173)                  │
│  - Plotly.js scattergl charts                    │
│  - Tailwind CSS, dark theme                      │
│  - WebSocket client                              │
└──────────────────┬───────────────────────────────┘
                   │ WebSocket (ws://host:8765)
┌──────────────────┴───────────────────────────────┐
│  Python WebSocket Server (asyncio + websockets)  │
│  - State machine (V1 pattern, proven)            │
│  - Captures raw ADC bursts                       │
│  - Computes Welch PSD on raw samples             │
│  - Crops to requested span, sends to frontend    │
└──────────────────┬───────────────────────────────┘
                   │
┌──────────────────┴───────────────────────────────┐
│  Existing Backend (vsa.capture_raw_adc_burst)    │
│  + scipy.signal.welch for PSD computation        │
└──────────────────────────────────────────────────┘
```

**What stays from V1:** WebSocket server architecture (asyncio, state
machine, single-client, ping/pong, orjson), Vue scaffold, Tailwind,
Plotly, IHardwareBackend protocol, composable patterns.

**What changes:** Backend capture method (raw ADC burst + FFT replaces
emission_sweep), frontend layout (Signal Hound-style), controls
(RBW/VBW instead of frequency_step/averages), marker support.

---

## Data Flow: How One Frame Is Produced

### Single-chunk case (span < IF bandwidth, typical)

```
1. User sets: center=6.68 GHz, span=5 MHz, RBW=1 kHz, VBW averages=10
2. Backend computes: LO = center - IF_target (e.g., 6.68 - 0.05 = 6.63 GHz)
3. Backend sets LO once (stays there for all frames)
4. For each VBW average (10 bursts):
   a. capture_raw_adc_burst() → raw samples at 1 GSPS
   b. scipy.signal.welch(raw, fs=1e9, nperseg=nperseg) → PSD
   c. Accumulate PSD in linear power
5. Average accumulated PSDs → convert to dBm
6. Frequency axis: IF frequencies → add LO freq → absolute RF
7. Crop to [center - span/2, center + span/2]
8. Send {frequency_hz, power_dbm} to frontend
9. In continuous mode: repeat from step 4
```

### Multi-chunk case (span > IF bandwidth)

```
1. Divide span into chunks, each fitting within IF bandwidth
   e.g., 200 MHz span with 80 MHz usable IF → 3 chunks
2. For each chunk:
   a. Compute chunk's LO frequency
   b. Set LO
   c. Capture + FFT + average (same as single-chunk steps 4-5)
   d. Store chunk spectrum
3. Stitch all chunks into one continuous spectrum
4. Crop to requested span
5. Send to frontend
```

**Chunk overlap:** Adjacent chunks overlap by 20% of the usable IF
bandwidth. Each chunk is cropped to its center 80% before stitching to
avoid edge roll-off from the Welch window. This eliminates
discontinuities at chunk boundaries.

**LO settling:** After each LO frequency change, wait 1 ms
(`time.sleep(0.001)`) for the SignalCore to settle before capturing.

The frontend doesn't know how many chunks were used — it always receives
a single `{frequency_hz, power_dbm}` array pair.

### Key parameters

**nperseg** = `int(1e9 / rbw_hz)`. User sets RBW in Hz, backend derives
nperseg. Example: RBW=1 kHz → nperseg=1,000,000 (1M samples = 1 ms burst).

**Burst length is dynamically derived from RBW.** The burst must contain
at least `nperseg` samples. The backend computes:
`burst_duration_ns = max(nperseg, nperseg * 2)` (2x for at least one
Welch segment overlap). For VBW averaging, multiple bursts of this
length are captured and their PSDs averaged.

**This means the QM config must be rebuilt when RBW changes**, because
`burst_readout_length_ns` is baked into the config at `open_qm()` time.
The backend handles this transparently: if RBW changes, it calls
`disconnect()` then `connect()` with the new burst length. This takes
~1-2 seconds. To avoid frequent rebuilds, the backend can round up to
the next power-of-2 burst length and cache configs.

**Minimum RBW** is limited by the OPX max pulse length (67 ms = 67M
samples). At 1 GSPS: nperseg=67,000,000 → RBW ≈ 15 Hz. Practically,
RBW below 100 Hz is unlikely to be useful for a real-time SA.

**Default burst length**: 10 ms (10M samples). Supports RBW down to
100 Hz without a config rebuild. The `connect` config accepts an
optional `burst_duration_ns` (default 10,000,000).

**Usable IF bandwidth**: The OPX IF range is 20-100 MHz. With LO
parking at center - 50 MHz, the signal sits around 50 MHz IF, giving
~80 MHz of usable bandwidth (20-100 MHz). For spans < 80 MHz, one
chunk suffices.

**Note on `if_frequency_hz`:** In raw ADC mode, the NCO frequency set
by `update_frequency` in the QUA program is irrelevant — the raw ADC
captures ALL content in the ADC's Nyquist band regardless of NCO
setting. The backend passes a nominal IF value to satisfy the API, but
the FFT sees the full 0-500 MHz band. The spectrum is cropped to the
desired span after the FFT.

**Default RBW Shape:** Hann (ENBW=1.50). Matches the codebase default.
Flat Top (ENBW=3.77) available for amplitude-accurate measurements.

---

## IHardwareBackend Changes

Replace `run_emission_sweep` with `capture_spectrum`:

```python
class IHardwareBackend(Protocol):
    def connect(self, config: dict) -> None: ...
    def disconnect(self) -> None: ...
    def get_status(self) -> dict: ...

    # NEW — replaces run_emission_sweep
    def capture_spectrum(self, settings: dict) -> dict:
        # settings: center_frequency_hz, span_frequency_hz, rbw_hz,
        #           vbw_averages, burst_duration_ns (optional)
        # Returns: {frequency_hz: np.ndarray, power_dbm: np.ndarray,
        #           num_points: int, elapsed_seconds: float}
        ...
```

`QMBackend.capture_spectrum()` implementation:
1. Compute chunk plan (how many LO positions needed)
2. For each chunk:
   - Set LO frequency
   - Loop `vbw_averages` times:
     - `self._vsa.capture_raw_adc_burst(if_frequency_hz=chunk_if)`
     - `scipy.signal.welch(raw_adc, fs=1e9, nperseg=nperseg, detrend='constant')`
     - Accumulate PSD in linear power
   - Average accumulated PSDs
3. Stitch chunks (if multiple), crop to span
4. Convert IF → absolute RF frequencies
5. Convert PSD to dBm (see "PSD to dBm Conversion" section below)
6. Return dict

---

## WebSocket Protocol Changes

### Commands (frontend → backend)

```json
{"type": "connect", "config": {
    "lo_serial": "10002F1B",
    "lo_power_dbm": 21.0,
    "qm_host": "192.168.88.10",
    "burst_duration_ns": 10000000
}}

{"type": "start_sweep", "params": {
    "center_frequency_hz": 6.68e9,
    "span_frequency_hz": 5e6,
    "rbw_hz": 1000,
    "vbw_averages": 10
}}

{"type": "start_continuous", "params": {...}}
{"type": "stop"}
{"type": "update_params", "params": {"rbw_hz": 10000}}
{"type": "disconnect"}
```

### Responses (backend → frontend)

```json
{"type": "sweep_result", "data": {
    "frequency_hz": [...],
    "power_dbm": [...],
    "num_points": 2110,
    "elapsed_seconds": 0.068,
    "sweep_number": 1
}}

{"type": "status", "data": {"state": "idle", "hardware_connected": true}}
{"type": "error", "data": {"message": "..."}}
```

### What changed from V1

- `readout_length_ns` and `window_type` removed from `connect` config
  (not relevant for raw ADC mode — RBW shape is set per-sweep)
- `frequency_step_hz` and `number_of_averages` replaced by `rbw_hz`
  and `vbw_averages`
- Response includes `num_points` for frontend info display

### What stays from V1

- Same state machine (disconnected/connecting/idle/sweeping/continuous/error)
- Same concurrency model (asyncio.create_task for all sweeps)
- Same on_task_done callback pattern
- Same single-client, ping/pong, orjson
- Same command types (connect/disconnect/start_sweep/start_continuous/stop/update_params)
- `update_params` still only valid in continuous mode
- `update_params` rejects `rbw_hz` changes (requires config rebuild →
  server handles transparently by reconnecting). Center, span, and
  vbw_averages CAN be updated live.
- `run_emission_sweep` is removed entirely from `IHardwareBackend`.
  V2 completely replaces V1. The stepped emission sweep mode is gone.

---

## Frontend Layout

Gmail-style three-column: thin nav, controls column, main plot area.

```
┌────┬──────────────────┬───────────────────────────────────────────┐
│    │                  │ Ref -10.0 dBm  RBW 1 kHz  VBW 1 kHz      │
│ N  │  ── Frequency ── │ Mkr 1: 6.6795 GHz, -45.08 dBm            │
│ A  │  Center [GHz]    │┌─────────────────────────────────────────┐│
│ V  │  Span   [MHz]    ││                                         ││
│    │  Start  [GHz]    ││                   ╱╲                    ││
│ ── │  Stop   [GHz]    ││          ╱╲╱╲╱╲╱╲╱  ╲╱╲╱╲╱╲╱╲╱╲╱╲╱╲  ││
│ SA │                  ││                                         ││
│ PN │  [Full Span]     │└─────────────────────────────────────────┘│
│ AD │  [Zero Span]     │ Start 6.679 GHz  Center 6.680  Stop 6.680│
│    │                  │ Span 500 kHz           Swp 68ms (2110 pts)│
│    │  ── Bandwidth ── │                                           │
│    │  RBW Shape [▼]   │                                           │
│    │  RBW [kHz]       │                                           │
│    │  VBW Avg [count] │                                           │
│    │                  │                                           │
│    │  ── Amplitude ── │                                           │
│    │  Ref Level [dBm] │                                           │
│    │  Div [dB]        │                                           │
│    │                  │                                           │
│    │  ── Actions ──   │                                           │
│    │  [▶ Single]      │                                           │
│    │  [⟳ Auto]        │                                           │
│    │  [⏹ Stop]       │                                           │
│    │  [Peak Search]   │                                           │
│    │  [Export CSV]    │                                           │
│    │                  │                                           │
│    │  ── Connection ──│                                           │
│    │  WS URL          │                                           │
│    │  LO Serial       │                                           │
│    │  QM Host         ├───────────────────────────────────────────┤
│    │  [Connect]       │ Connected ● │ Idle │ Swp 23 │ 68ms       │
└────┴──────────────────┴───────────────────────────────────────────┘
```

### Nav bar (left, ~60px)
Vertical icon tabs. SA active. PN and AD grayed stubs for future.

### Controls column (~250px, scrollable)
- **Frequency:** Center, Span, Start, Stop (linked — changing center
  updates start/stop, changing start/stop updates center/span). Full
  Span sets to max IF bandwidth. Zero Span parks at center (future).
- **Bandwidth:** RBW Shape dropdown (Hann, Blackman, Flat Top). RBW in
  kHz. VBW as average count.
- **Amplitude:** Ref Level (dBm, sets y-axis max), Div (dB per grid
  division).
- **Actions:** Single, Auto (continuous), Stop, Peak Search, Export CSV.
- **Connection:** WebSocket URL, LO serial, QM host, Connect/Disconnect.

### Main plot area (flex-grow)
- **Info bar above plot:** Ref level, RBW, VBW, marker readout
- **Plot:** Plotly scattergl. Linear x-axis (frequency in GHz). Linear
  y-axis (power in dBm). Y-axis range: [Ref Level - 10*Div, Ref Level].
  Grid lines at Div spacing.
- **Info bar below plot:** Start freq, Center freq, Stop freq, Span,
  Sweep time, number of points.
- **Marker:** Click to place. Diamond marker annotation showing freq +
  power. Peak Search button snaps marker to maximum point.

### Status bar (bottom)
Connection dot, state, sweep count, elapsed time.

---

## Marker Implementation

**One marker, simple behavior:**
- Click anywhere on the plot → marker snaps to nearest data point
- Marker shows as a diamond annotation at (freq, power)
- Readout in info bar: "Mkr 1: 6.6795 GHz, -45.08 dBm"
- Peak Search button: find argmax of power_dbm array, place marker there
- Marker persists across sweep updates (snaps to same frequency bin)

Implemented entirely in the frontend — no backend involvement.

---

## Frequency Linkage

Center, Span, Start, Stop are linked:
- `start = center - span / 2`
- `stop = center + span / 2`
- Changing center or span → recompute start/stop
- Changing start or stop → recompute center/span
- The backend always receives `center_frequency_hz` and `span_frequency_hz`

---

## File Structure

```
dashboard/
  backend/
    __init__.py
    server.py               # asyncio WebSocket server (refactored from V1)
    hardware_interface.py    # IHardwareBackend with capture_spectrum
    qm_backend.py            # QM implementation with raw ADC + FFT
  frontend/
    package.json
    vite.config.ts
    index.html
    src/
      main.ts
      App.vue
      components/
        NavBar.vue
        ControlPanel.vue
        FrequencyControls.vue
        BandwidthControls.vue
        AmplitudeControls.vue
        ActionButtons.vue
        ConnectionConfig.vue
        SpectrumPlot.vue      # main plot with marker support
        InfoBarTop.vue        # ref, RBW, VBW, marker readout
        InfoBarBottom.vue     # start/center/stop/span, sweep time
        StatusBar.vue
      composables/
        useWebSocket.ts       # reuse from V1 (proven)
        useSweepStore.ts      # refactored: RBW/VBW instead of step/avg
        useMarker.ts          # marker state + peak search
      types/
        messages.ts           # updated for new protocol
```

---

## What This Does NOT Include

- Phase noise / Allan deviation modes (future, nav stubs only)
- Device control panel (attenuators, switches, current sources)
- Multiple traces / trace math
- Zero Span mode (future — uses gapless capture at single frequency)
- Spectrogram / persistence display
- Data persistence / database
- Authentication

---

## PSD to dBm Conversion

The raw ADC captures voltage samples. `scipy.signal.welch` with a real
input and `return_onesided=True` produces a one-sided PSD in V²/Hz.

**Canonical formula (one formula, used everywhere):**
```
power_dbm = 10 * log10(psd_v2_per_hz * rbw_noise_hz / 50.0) + 30
```

Where:
- `psd_v2_per_hz` = Welch output (V²/Hz, one-sided)
- `rbw_noise_hz` = noise bandwidth = `fs / nperseg * ENBW_window`
  (ENBW = 1.50 for Hann, 1.73 for Blackman, 3.77 for Flat Top)
- `/ 50.0` converts V² to watts (assuming 50Ω)
- `+ 30` converts dBW to dBm

**Note on ENBW:** The user-facing "RBW" control sets the bin spacing
(`fs / nperseg`). The actual noise bandwidth is wider by the ENBW factor
of the chosen window. The conversion formula uses the noise bandwidth
for power-accurate display. For Hann (default): ENBW = 1.50, so
noise BW = 1.5 × bin spacing.

**Note on calibration:** The 50Ω assumption and ADC voltage scaling may
not be perfectly calibrated. For relative measurements (comparing peaks,
reading noise floor shape), this is fine. For absolute dBm accuracy,
a calibration factor can be added later. Not in scope for V2.

**Which ADC channel:** Use `adc_input_1` only. `adc_input_2` is stored
for diagnostics but not used in the FFT SA pipeline (same convention as
the phase noise fast tier).

---

## Running the System

**Lab PC:**
```bash
cd ENTRAINMENT_uv
uv run python -m dashboard.backend.server --host 0.0.0.0 --port 8765
```

**Any machine:**
```bash
cd ENTRAINMENT_uv/dashboard/frontend
npm run dev
# Point WebSocket URL at lab PC IP (or use Tailscale)
```
