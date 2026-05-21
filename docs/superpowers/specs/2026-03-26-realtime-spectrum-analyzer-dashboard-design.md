# Real-Time Spectrum Analyzer Dashboard — Design Spec

**Date:** 2026-03-26
**Status:** Draft (v4)
**Scope:** First sub-project of the Entrainment Control Center. Implements
a live spectrum analyzer mode with a Vue frontend streaming data from the
existing VSA backend over WebSockets.

---

## Problem

All current measurement workflows are batch scripts: run a Python script,
wait for it to finish, look at a matplotlib plot. There's no way to see
the spectrum in real time, tweak parameters on the fly, or monitor an
experiment while it runs. The user previously built a PyQt dashboard for
another paper and it was a "game-changer" — but PyQt had single-thread
rendering issues and was ugly.

---

## Architecture

Three processes on the same machine (or across LAN via VPN):

```
┌──────────────────────────────────────────────────────┐
│  Vue Frontend (Vite dev server, port 5173)           │
│  - Plotly.js for real-time charts                    │
│  - Tailwind CSS for UI                               │
│  - WebSocket client                                  │
└───────────────────┬──────────────────────────────────┘
                    │ WebSocket (ws://host:8765)
┌───────────────────┴──────────────────────────────────┐
│  Python WebSocket Server (asyncio + websockets)      │
│  - Receives commands (start sweep, change params)    │
│  - Streams results back (sweep data, progress)       │
│  - Manages hardware lifecycle                        │
└───────────────────┬──────────────────────────────────┘
                    │ Direct Python calls
┌───────────────────┴──────────────────────────────────┐
│  Existing Backend (vsa/, vna/, frequency_stability/) │
│  - VectorSignalAnalyzer.emission_sweep()             │
│  - SignalCoreLO                                      │
│  - build_vsa_config()                                │
└──────────────────────────────────────────────────────┘
```

**Why WebSockets (not REST):** Push-based streaming. The server sends
sweep results continuously as they complete. REST would require polling.

**Why separate processes:** The frontend renders at 60fps in the browser.
The Python backend blocks on hardware I/O. Decoupling them via WebSockets
eliminates the PyQt single-thread rendering bottleneck entirely.

**Remote operation:** The backend binds to `0.0.0.0:8765` so the frontend
can run on a different machine (e.g., home PC connecting to lab PC over
VPN). The frontend's WebSocket URL is configurable — defaults to
`ws://localhost:8765`, change to `ws://<lab-ip>:8765` for remote use.

---

## Hardware Abstraction

The WebSocket server talks to an `IHardwareBackend` interface, not
directly to QM classes. This enables future hardware swaps.

```python
class IHardwareBackend(Protocol):
    def connect(self, config: dict) -> None: ...
    def disconnect(self) -> None: ...
    def run_emission_sweep(self, settings: dict) -> dict: ...
    def get_status(self) -> dict: ...
```

**`QMBackend`** — the first implementation. Wraps:
- `QuantumMachinesManager` + `open_qm(config)`
- `VectorSignalAnalyzer` + `EmissionSweepSettings`
- `SignalCoreLO`

The `connect()` method initializes hardware (LO, QM connection, config).
`run_emission_sweep()` calls `vsa.emission_sweep()` and returns a dict
with `frequency_hz`, `power_dbm`, `phase_radians` arrays (numpy ok —
orjson handles serialization).
`disconnect()` turns off LO and closes QM connection.
`get_status()` returns `{"state": str, "hardware_connected": bool}` plus
optional backend-specific fields (LO lock status, QM health).

Future: `RFSoCBackend` implements the same interface for AMD RFSoC4x2.

---

## WebSocket Protocol

JSON text frames. `orjson.dumps().decode("utf-8")` on the backend
ensures text (not binary) WebSocket frames. Frontend uses standard
`JSON.parse()`.

### Frontend → Backend (commands)

```json
{"type": "connect", "config": {
    "lo_serial": "10002F1B",
    "lo_power_dbm": 21.0,
    "qm_host": "192.168.88.10",
    "readout_length_ns": 1000,
    "window_type": "RECTANGULAR"
}}

{"type": "start_sweep", "params": {
    "center_frequency_hz": 6.68e9,
    "span_frequency_hz": 5e6,
    "frequency_step_hz": 10000,
    "number_of_averages": 50
}}

{"type": "start_continuous", "params": {...}}

{"type": "stop"}

{"type": "update_params", "params": {"number_of_averages": 100}}

{"type": "disconnect"}
```

### Backend → Frontend (data/status)

```json
{"type": "sweep_result", "data": {
    "frequency_hz": [6.677e9, 6.67701e9, ...],
    "power_dbm": [-45.2, -44.8, ...],
    "phase_radians": [0.12, 0.15, ...],
    "sweep_number": 1,
    "elapsed_seconds": 2.3
}}

{"type": "status", "data": {
    "state": "disconnected|connecting|idle|sweeping|continuous|error",
    "hardware_connected": true
}}

{"type": "error", "data": {"message": "LO communication timeout"}}
```

### Important protocol notes

- **Config vs sweep params:** `readout_length_ns` and `window_type`
  belong ONLY in the `connect` message. They are baked into the QM config
  at `open_qm()` time. Changing them requires disconnect → reconnect.

- **ndarray serialization:** `orjson` handles numpy arrays natively.
  No `.tolist()` needed in the backend.

- **Export CSV:** Frontend-only operation. No backend message needed.

- **Single client mode:** Server rejects new connections when one is
  active. Dead connection detection via ping/pong frees the slot.

- **Mid-sweep stop:** `stop` takes effect after the current sweep
  completes. Frontend shows "Stopping after current sweep..."

- **Reconnection:** `useWebSocket.ts` implements exponential backoff
  (1s, 2s, 4s, 8s, max 30s). On reconnect, sends fresh `connect`.

- **Frequency axis:** Backend sends Hz. Frontend divides by 1e6 for
  display (MHz) via Plotly tick formatting.

- **Dependencies:** `websockets` and `orjson` added to `pyproject.toml`.

---

## Frontend Layout

```
┌──────┬────────────────────┬─────────────────────────────────────┐
│ NAV  │  Controls (250px)  │  Plots (fills remaining width)      │
│      │                    │                                     │
│ [SA] │  Center Freq       │  ┌─────────────────────────────┐   │
│ [PN] │  Span              │  │  Amplitude (Power vs Freq)  │   │
│ [AD] │  Freq Step / RBW   │  │  Plotly linear chart        │   │
│      │  Averages          │  └─────────────────────────────┘   │
│      │  Readout Length     │                                     │
│      │  Window Type        │  ┌─────────────────────────────┐   │
│      │                    │  │  Phase (vs Freq)            │   │
│      │  ── Actions ──     │  │  Plotly linear chart        │   │
│      │  Run Single        │  └─────────────────────────────┘   │
│      │  Continuous         │                                     │
│      │  Stop              │  ── Status Bar ──                   │
│      │  Export CSV        │  Connected ● | Sweep 23/50 | 2.3s  │
│      │                    │                                     │
└──────┴────────────────────┴─────────────────────────────────────┘
```

**Nav bar (left, ~60px):** Vertical icon tabs. SA is active. PN and AD
are grayed-out stubs (future sub-projects).

**Controls column (~250px, scrollable):**
- Numeric inputs: center_frequency_hz, span_frequency_hz,
  frequency_step_hz, number_of_averages
- Config inputs (disabled during sweeps): readout_length_ns, window_type
- Action buttons: Run Single, Continuous, Stop, Export CSV
- Connection section: LO serial, QM host, Connect/Disconnect

**Plots column (flex-grow):**
- Top: Amplitude plot — linear x (frequency MHz), linear y (dBm)
- Bottom: Phase plot — linear x (frequency MHz), linear y (radians)
- Use `scattergl` (WebGL) trace type for performance at continuous rates
- Both resize responsively

**Status bar (bottom):**
- WebSocket connection indicator (green/red dot)
- Current state and sweep progress
- Last sweep elapsed time

---

## Frontend Tech Stack

- **Vue 3** (Composition API + `<script setup>`)
- **Vite** (dev server + build)
- **Tailwind CSS** (use frontend-design skill for quality)
- **Plotly.js** via `plotly.js-dist-min` (real-time charts with `scattergl`)
- **TypeScript** (type safety for WebSocket messages)

### Component tree

```
App.vue
  ├── NavBar.vue
  ├── ControlPanel.vue
  │     ├── ConnectionConfig.vue
  │     ├── SweepParams.vue
  │     └── ActionButtons.vue
  ├── PlotArea.vue
  │     ├── SpectrumPlot.vue
  │     └── PhasePlot.vue
  └── StatusBar.vue
```

### Key composables

**`useWebSocket.ts`** — WebSocket connection with exponential backoff
reconnection. Exposes reactive `status`, `send()`, event callbacks.

**`useSweepStore.ts`** — reactive state for sweep params, latest data,
progress. Debounces `update_params` for rapid slider changes.

---

## Backend Tech Stack

- **Python 3.11**
- **`websockets`** (async WebSocket server)
- **`asyncio`** (event loop + executor threads)
- **`orjson`** (fast JSON with native numpy support)

### Server concurrency model

**Critical rules:**
1. ALL sweeps (single AND continuous) are background tasks via
   `asyncio.create_task()`. The dispatch loop NEVER blocks.
2. State machine is enforced in code — every command checks state first.
3. `on_task_done` callback syncs state when tasks finish for any reason.

```python
hardware_executor = ThreadPoolExecutor(max_workers=1)
active_connection = None  # module-level — tracks the single allowed client

async def handler(websocket):
    global active_connection
    if active_connection is not None:
        await websocket.close(4000, "Another client is connected")
        return
    active_connection = websocket
    state = "disconnected"
    cancel_event = asyncio.Event()
    sweep_task = None
    shared_params = {}
    backend = None

    async def send_json(data):
        try:
            await websocket.send(orjson.dumps(data).decode("utf-8"))
        except websockets.ConnectionClosed:
            pass

    def on_task_done(task):
        nonlocal state
        # Only transition to idle if we're still in a sweep state.
        # If disconnect already moved us to "disconnected", don't overwrite.
        if state in ("sweeping", "continuous"):
            state = "idle"

    try:
        async for message in websocket:
            command = orjson.loads(message)
            command_type = command.get("type")
            params = command.get("params", {})

            if command_type == "connect":
                if state not in ("disconnected", "error"):
                    await send_json({"type": "error",
                        "data": {"message": "Already connected"}})
                    continue
                state = "connecting"
                try:
                    backend = QMBackend()
                    await asyncio.get_running_loop().run_in_executor(
                        hardware_executor, backend.connect, params)
                    state = "idle"
                    await send_json({"type": "status",
                        "data": backend.get_status()})
                except Exception as e:
                    state = "error"
                    await send_json({"type": "error",
                        "data": {"message": str(e)}})

            elif command_type == "disconnect":
                if state in ("sweeping", "continuous"):
                    cancel_event.set()
                if backend:
                    backend.disconnect()
                    backend = None
                state = "disconnected"
                await send_json({"type": "status",
                    "data": {"state": "disconnected"}})

            elif command_type == "start_sweep":
                if state != "idle":
                    await send_json({"type": "error",
                        "data": {"message":
                            f"Cannot sweep in state: {state}"}})
                    continue
                state = "sweeping"
                cancel_event.clear()
                sweep_task = asyncio.create_task(
                    single_sweep(backend, params,
                                  cancel_event, send_json))
                sweep_task.add_done_callback(on_task_done)

            elif command_type == "start_continuous":
                if state != "idle":
                    await send_json({"type": "error",
                        "data": {"message":
                            f"Cannot start in state: {state}"}})
                    continue
                state = "continuous"
                cancel_event.clear()
                shared_params.clear()
                shared_params.update(copy.deepcopy(params))
                sweep_task = asyncio.create_task(
                    continuous_loop(backend, shared_params,
                                    cancel_event, send_json))
                sweep_task.add_done_callback(on_task_done)

            elif command_type == "stop":
                if state in ("sweeping", "continuous"):
                    cancel_event.set()

            elif command_type == "update_params":
                if state != "continuous":
                    await send_json({"type": "error",
                        "data": {"message":
                            "update_params only in continuous mode"}})
                    continue
                rejected = {"readout_length_ns", "window_type"} \
                    & set(params.keys())
                if rejected:
                    await send_json({"type": "error",
                        "data": {"message":
                            f"Requires reconnect: {rejected}"}})
                    continue
                # Thread-safe: both .update() and deepcopy in loop
                # run on the event loop thread (no preemption).
                shared_params.update(copy.deepcopy(params))

    except websockets.ConnectionClosed:
        cancel_event.set()
        if backend:
            backend.disconnect()
    finally:
        active_connection = None  # free the single-client slot


async def single_sweep(backend, params, cancel_event, send_json):
    try:
        result = await asyncio.get_running_loop().run_in_executor(
            hardware_executor, backend.run_emission_sweep,
            copy.deepcopy(params))
        if not cancel_event.is_set():
            await send_json({"type": "sweep_result", "data": result})
    except Exception as e:
        await send_json({"type": "error",
            "data": {"message": str(e)}})


async def continuous_loop(backend, shared_params,
                           cancel_event, send_json):
    consecutive_errors = 0
    while not cancel_event.is_set():
        try:
            snapshot = copy.deepcopy(shared_params)
            result = await asyncio.get_running_loop().run_in_executor(
                hardware_executor, backend.run_emission_sweep, snapshot)
            await send_json({"type": "sweep_result", "data": result})
            consecutive_errors = 0
        except websockets.ConnectionClosed:
            break
        except Exception as e:
            consecutive_errors += 1
            await send_json({"type": "error",
                "data": {"message": str(e)}})
            if consecutive_errors >= 5:
                await send_json({"type": "error",
                    "data": {"message": "Too many errors, stopping"}})
                break
            await asyncio.sleep(1)


async def main():
    async with websockets.serve(
        handler, "0.0.0.0", 8765,
        ping_interval=10, ping_timeout=5,
    ):
        await asyncio.Future()
```

### Server state machine

| Current State | Valid Commands | Next State |
|---|---|---|
| `disconnected` | `connect` | `connecting` → `idle` or `error` |
| `idle` | `start_sweep`, `start_continuous`, `disconnect` | `sweeping`, `continuous`, `disconnected` |
| `sweeping` | `stop`, `disconnect` | `idle` (after completion), `disconnected` |
| `continuous` | `stop`, `update_params`, `disconnect` | `idle` (after stop), `disconnected` |
| `error` | `connect`, `disconnect` | `connecting`, `disconnected` |

Invalid commands are rejected with an `error` message. State is enforced
with guard clauses at the top of every command handler.

### Connection health

- **Ping/pong:** `websockets.serve(ping_interval=10, ping_timeout=5)` —
  built-in keepalive. Dead connections raise `ConnectionClosed`.
- **Single client:** Reject new connections when one is active. Missed
  pongs free the slot automatically.
- **`get_status()`:** Called on successful `connect` and broadcast with
  each heartbeat ping cycle.

### Input validation

Params validated against `EmissionSweepSettings.validate()` constraints:
- `center_frequency_hz` > 0
- `span_frequency_hz` > 0
- `frequency_step_hz` > 0
- `number_of_averages` >= 1
- Computed IF must stay within [20 MHz, 100 MHz] (OPX IF range —
  20 MHz min avoids 1/f corner, 100 MHz is firmware ceiling)

Invalid params rejected with `error` before any hardware call.

---

## File Structure

```
dashboard/
  backend/
    __init__.py
    server.py
    hardware_interface.py
    qm_backend.py
  frontend/
    package.json
    vite.config.ts
    tailwind.config.js
    tsconfig.json
    index.html
    src/
      main.ts
      App.vue
      components/
        NavBar.vue
        ControlPanel.vue
        ConnectionConfig.vue
        SweepParams.vue
        ActionButtons.vue
        PlotArea.vue
        SpectrumPlot.vue
        PhasePlot.vue
        StatusBar.vue
      composables/
        useWebSocket.ts
        useSweepStore.ts
      types/
        messages.ts
```

---

## What This Sub-Project Does NOT Include

- Phase noise / Allan deviation modes (future, nav stubs only)
- Device control panel (attenuators, switches, current sources)
- Data persistence / database
- Authentication / multi-user
- Raw ADC burst mode
- AM noise analysis

---

## Running the System

**Lab PC (backend with QM hardware):**
```bash
cd ENTRAINMENT_uv
uv run python -m dashboard.backend.server --host 0.0.0.0 --port 8765
```

**Any machine (frontend):**
```bash
cd ENTRAINMENT_uv/dashboard/frontend
npm install
npm run dev
# Opens http://localhost:5173
# Point WebSocket URL at lab PC IP for remote use
```
