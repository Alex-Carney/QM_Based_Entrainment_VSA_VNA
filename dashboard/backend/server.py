from __future__ import annotations

import argparse
import asyncio
import copy
from concurrent.futures import ThreadPoolExecutor

import orjson
import websockets

from dashboard.backend.qm_backend import QMBackend


# Single executor thread — prevents concurrent hardware access
hardware_executor = ThreadPoolExecutor(max_workers=1)

# Single-client enforcement — one operator per instrument
active_connection = None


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
    # Prevent GC of fire-and-forget tasks (Python 3.11 silently drops them)
    background_tasks = set()

    async def send_json(data):
        try:
            await websocket.send(
                orjson.dumps(data, option=orjson.OPT_SERIALIZE_NUMPY)
                .decode("utf-8")
            )
        except websockets.ConnectionClosed:
            pass

    def on_task_done(task):
        nonlocal state, sweep_task
        if task.cancelled():
            return
        # Don't overwrite disconnected (set by disconnect handler)
        if state not in ("sweeping", "continuous"):
            return
        # Check if task raised an unhandled exception
        try:
            task.result()
            state = "idle"
        except Exception as task_error:
            state = "error"
            # Send error details since the task may not have sent them
            err_task = asyncio.get_running_loop().create_task(
                send_json({"type": "error",
                    "data": {"message": f"Sweep task failed: {task_error}"}})
            )
            background_tasks.add(err_task)
            err_task.add_done_callback(background_tasks.discard)
        sweep_task = None
        # Notify frontend of state change
        # (backend may be None if disconnect ran first — state guard
        # above should have bailed, but guard defensively)
        status_data = {"state": state}
        if backend:
            status_data.update(backend.get_status())
        task = asyncio.get_running_loop().create_task(
            send_json({"type": "status", "data": status_data})
        )
        background_tasks.add(task)
        task.add_done_callback(background_tasks.discard)

    try:
        async for message in websocket:
            command = orjson.loads(message)
            command_type = command.get("type")
            params = command.get("params", {})

            # ── connect (uses "config" key, not "params") ──
            if command_type == "connect":
                if state not in ("disconnected", "error"):
                    await send_json({"type": "error",
                        "data": {"message": "Already connected"}})
                    continue
                connect_config = command.get("config", {})
                state = "connecting"
                try:
                    backend = QMBackend()
                    await asyncio.get_running_loop().run_in_executor(
                        hardware_executor, backend.connect, connect_config)
                    state = "idle"
                    await send_json({"type": "status",
                        "data": {**backend.get_status(), "state": state}})
                except Exception as error:
                    state = "error"
                    await send_json({"type": "error",
                        "data": {"message": str(error)}})

            # ── disconnect ──
            elif command_type == "disconnect":
                if state in ("sweeping", "continuous"):
                    cancel_event.set()
                    # Wait for sweep task to finish before tearing down hardware
                    if sweep_task and not sweep_task.done():
                        try:
                            await asyncio.wait_for(sweep_task, timeout=30.0)
                        except asyncio.TimeoutError:
                            pass
                if backend:
                    backend.disconnect()
                    backend = None
                state = "disconnected"
                await send_json({"type": "status",
                    "data": {"state": "disconnected"}})

            # ── start_sweep (single shot — background task) ──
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

            # ── start_continuous ──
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

            # ── stop ──
            elif command_type == "stop":
                if state in ("sweeping", "continuous"):
                    cancel_event.set()

            # ── update_params ──
            elif command_type == "update_params":
                if state != "continuous":
                    await send_json({"type": "error",
                        "data": {"message":
                            "update_params only in continuous mode"}})
                    continue
                # Reject config-level params (require reconnect)
                rejected = {"readout_length_ns", "window_type"} \
                    & set(params.keys())
                if rejected:
                    await send_json({"type": "error",
                        "data": {"message":
                            f"Requires reconnect: {rejected}"}})
                    continue
                # Thread-safe: both .update() here and deepcopy in loop
                # run on the asyncio event loop thread (no preemption).
                # This invariant MUST be preserved in any refactor.
                shared_params.update(copy.deepcopy(params))

    except websockets.ConnectionClosed:
        cancel_event.set()
        # Wait for sweep to finish before tearing down hardware
        if sweep_task and not sweep_task.done():
            try:
                await asyncio.wait_for(sweep_task, timeout=30.0)
            except asyncio.TimeoutError:
                pass
        if backend:
            backend.disconnect()
    finally:
        active_connection = None


async def single_sweep(backend, params, cancel_event, send_json):
    # Background task — doesn't block dispatch loop or heartbeat
    try:
        result = await asyncio.get_running_loop().run_in_executor(
            hardware_executor, backend.run_emission_sweep,
            copy.deepcopy(params))
        if not cancel_event.is_set():
            result["sweep_number"] = 1
            await send_json({"type": "sweep_result", "data": result})
    except websockets.ConnectionClosed:
        return  # connection gone — handler cleans up
    except Exception as error:
        await send_json({"type": "error",
            "data": {"message": str(error)}})
        raise  # re-raise so on_task_done transitions to "error"


async def continuous_loop(backend, shared_params,
                           cancel_event, send_json):
    consecutive_errors = 0
    sweep_number = 0
    while not cancel_event.is_set():
        try:
            snapshot = copy.deepcopy(shared_params)
            result = await asyncio.get_running_loop().run_in_executor(
                hardware_executor, backend.run_emission_sweep, snapshot)
            sweep_number += 1
            result["sweep_number"] = sweep_number
            await send_json({"type": "sweep_result", "data": result})
            consecutive_errors = 0
        except websockets.ConnectionClosed:
            break
        except Exception as error:
            consecutive_errors += 1
            await send_json({"type": "error",
                "data": {"message": str(error)}})
            if consecutive_errors >= 5:
                await send_json({"type": "error",
                    "data": {"message": "Too many errors, stopping"}})
                raise RuntimeError("Max consecutive errors reached")
            await asyncio.sleep(1)


async def main(host: str, port: int):
    print(f"Server running on ws://{host}:{port}")
    async with websockets.serve(
        handler, host, port,
        ping_interval=10, ping_timeout=5,
    ):
        await asyncio.Future()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Dashboard WebSocket server")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address")
    parser.add_argument("--port", type=int, default=8765, help="Port")
    arguments = parser.parse_args()
    asyncio.run(main(arguments.host, arguments.port))
