# Cached Baselines Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a persistent SQLite baseline cache so store-thru data survives frequency window changes and can be interpolated onto any requested grid.

**Architecture:** One new file `vna/baseline_cache.py` with SQLAlchemy model + `BaselineCache` class. Modify `vna/vna.py` to accept an optional cache and use it in `store_thru()` / `apply_baseline()`. Update `vna/__init__.py` exports.

**Tech Stack:** Python 3.11, SQLAlchemy, scipy (interp1d, savgol_filter), numpy

---

### Task 1: Add sqlalchemy dependency

**Files:**
- Modify: `pyproject.toml`

**Step 1: Add sqlalchemy**

Run: `cd "C:\Users\AlexPHD\Dartmouth College Dropbox\Alexander Carney\ENTRAINMENT_uv" && uv add sqlalchemy`

**Step 2: Verify import works**

Run: `uv run python -c "import sqlalchemy; print(sqlalchemy.__version__)"`

**Step 3: Commit**

```bash
git add pyproject.toml uv.lock
git commit -m "deps: add sqlalchemy for baseline cache"
```

---

### Task 2: BaselineCache — SQLAlchemy model and __init__

**Files:**
- Create: `vna/baseline_cache.py`

**Step 1: Write the model and constructor**

Create `vna/baseline_cache.py`:
```python
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from scipy.interpolate import interp1d
from scipy.signal import savgol_filter
from sqlalchemy import Column, DateTime, Float, create_engine
from sqlalchemy.orm import Session, declarative_base

Base = declarative_base()


# One row per frequency point in the baseline cache.
# Primary key on frequency_hz means INSERT OR REPLACE gives "newer wins" behavior.
class BaselinePoint(Base):
    __tablename__ = "baseline_points"

    frequency_hz = Column(Float, primary_key=True)
    power_dbm = Column(Float, nullable=False)
    phase_radians = Column(Float, nullable=False)
    stored_at = Column(DateTime, nullable=False)


# Persistent baseline cache backed by SQLite.
# Stores baseline power/phase as a function of frequency.
# On retrieval, interpolates onto any requested frequency grid.
class BaselineCache:

    def __init__(self, database_path: str = "cache/baseline_store_thru.db"):
        # Create parent directory if it doesn't exist
        database_file = Path(database_path)
        database_file.parent.mkdir(parents=True, exist_ok=True)

        self._engine = create_engine(f"sqlite:///{database_path}", echo=False)
        Base.metadata.create_all(self._engine)

    # Store baseline data for a set of frequencies.
    # Upserts — newer data at the same frequency overwrites older data.
    def store(
        self,
        frequency_axis_hz: np.ndarray,
        power_dbm: np.ndarray,
        phase_radians: np.ndarray,
    ) -> None:
        timestamp = datetime.now(timezone.utc)
        with Session(self._engine) as session:
            for i in range(len(frequency_axis_hz)):
                point = BaselinePoint(
                    frequency_hz=float(frequency_axis_hz[i]),
                    power_dbm=float(power_dbm[i]),
                    phase_radians=float(phase_radians[i]),
                    stored_at=timestamp,
                )
                session.merge(point)
            session.commit()

    # Retrieve baseline interpolated onto the requested frequency grid.
    # If savgol_window > 0, applies Savitzky-Golay smoothing after interpolation.
    # Prints a yellow warning if any cached data is older than 1 day.
    # Returns (power_dbm_baseline, phase_radians_baseline) as numpy arrays.
    def retrieve(
        self,
        requested_frequencies_hz: np.ndarray,
        savgol_window: int = 0,
        savgol_polyorder: int = 3,
    ) -> tuple[np.ndarray, np.ndarray]:
        with Session(self._engine) as session:
            all_points = (
                session.query(BaselinePoint)
                .order_by(BaselinePoint.frequency_hz)
                .all()
            )

        if len(all_points) == 0:
            raise ValueError("Baseline cache is empty. Call store_thru() first.")

        cached_frequencies = np.array([point.frequency_hz for point in all_points])
        cached_power = np.array([point.power_dbm for point in all_points])
        cached_phase = np.array([point.phase_radians for point in all_points])
        cached_timestamps = [point.stored_at for point in all_points]

        # Check if requested range is within cached range
        if requested_frequencies_hz.min() < cached_frequencies.min():
            raise ValueError(
                f"Requested frequency {requested_frequencies_hz.min() / 1e9:.6f} GHz "
                f"is below cached range (min: {cached_frequencies.min() / 1e9:.6f} GHz)."
            )
        if requested_frequencies_hz.max() > cached_frequencies.max():
            raise ValueError(
                f"Requested frequency {requested_frequencies_hz.max() / 1e9:.6f} GHz "
                f"is above cached range (max: {cached_frequencies.max() / 1e9:.6f} GHz)."
            )

        # Interpolate onto requested grid
        power_interpolator = interp1d(cached_frequencies, cached_power, kind="cubic")
        phase_interpolator = interp1d(cached_frequencies, cached_phase, kind="cubic")

        power_baseline = power_interpolator(requested_frequencies_hz)
        phase_baseline = phase_interpolator(requested_frequencies_hz)

        # Optional Savitzky-Golay smoothing
        if savgol_window > 0:
            power_baseline = savgol_filter(power_baseline, savgol_window, savgol_polyorder)
            phase_baseline = savgol_filter(phase_baseline, savgol_window, savgol_polyorder)

        # Staleness warning
        now = datetime.now(timezone.utc)
        oldest_timestamp = min(cached_timestamps)
        # Handle naive datetimes from SQLite (no timezone info stored)
        if oldest_timestamp.tzinfo is None:
            oldest_timestamp = oldest_timestamp.replace(tzinfo=timezone.utc)
        age_seconds = (now - oldest_timestamp).total_seconds()
        if age_seconds > 86400:
            print(
                f"\033[93m\u26a0\ufe0f Baseline data includes points older than 1 day "
                f"(oldest: {oldest_timestamp.strftime('%Y-%m-%d %H:%M:%S')} UTC). "
                f"Consider re-running store_thru().\033[0m"
            )

        return power_baseline, phase_baseline

    # Delete all cached baseline data
    def clear(self) -> None:
        with Session(self._engine) as session:
            session.query(BaselinePoint).delete()
            session.commit()

    # Return (min_freq_hz, max_freq_hz, number_of_points) for what's in the cache.
    # Returns (0, 0, 0) if the cache is empty.
    def get_frequency_coverage(self) -> tuple[float, float, int]:
        with Session(self._engine) as session:
            all_points = (
                session.query(BaselinePoint.frequency_hz)
                .order_by(BaselinePoint.frequency_hz)
                .all()
            )
        if len(all_points) == 0:
            return (0.0, 0.0, 0)
        frequencies = [point[0] for point in all_points]
        return (frequencies[0], frequencies[-1], len(frequencies))
```

**Step 2: Verify it imports and can create a DB**

Run:
```bash
uv run python -c "
from vna.baseline_cache import BaselineCache
cache = BaselineCache()
print(f'Coverage: {cache.get_frequency_coverage()}')
print('BaselineCache OK')
"
```

Expected: prints `Coverage: (0.0, 0.0, 0)` and `BaselineCache OK`. A file `cache/baseline_store_thru.db` should be created.

**Step 3: Clean up the test DB**

Run: `rm -f cache/baseline_store_thru.db`

**Step 4: Commit**

```bash
git add vna/baseline_cache.py
git commit -m "feat(vna): add BaselineCache with SQLAlchemy model"
```

---

### Task 3: Verify store and retrieve round-trip

This task verifies the cache works end-to-end with a quick manual check (no test files).

**Step 1: Run a round-trip verification**

Run:
```bash
uv run python -c "
import numpy as np
from vna.baseline_cache import BaselineCache

cache = BaselineCache('cache/test_baseline.db')

# Store 100 points from 5.9 to 6.1 GHz
frequencies = np.linspace(5.9e9, 6.1e9, 100)
power = np.linspace(-30, -20, 100)  # fake ramp
phase = np.linspace(0, 1.5, 100)    # fake ramp
cache.store(frequencies, power, phase)

# Retrieve at a different grid (50 points, shifted)
requested = np.linspace(5.95e9, 6.05e9, 50)
retrieved_power, retrieved_phase = cache.retrieve(requested)

# Check shapes and rough values
assert retrieved_power.shape == (50,), f'shape: {retrieved_power.shape}'
assert -30 < retrieved_power[0] < -20, f'power[0]: {retrieved_power[0]}'

coverage = cache.get_frequency_coverage()
print(f'Coverage: {coverage[0]/1e9:.3f} - {coverage[1]/1e9:.3f} GHz, {coverage[2]} points')
print(f'Retrieved power range: {retrieved_power.min():.1f} to {retrieved_power.max():.1f} dBm')
print('Round-trip OK')
"
```

Expected: prints coverage, power range, and `Round-trip OK`.

**Step 2: Clean up**

Run: `rm -f cache/test_baseline.db`

---

### Task 4: Integrate BaselineCache into VectorNetworkAnalyzer

**Files:**
- Modify: `vna/vna.py`

**Step 1: Add optional baseline_cache parameter to __init__**

In `vna/vna.py`, change the `VectorNetworkAnalyzer.__init__` method:

Replace:
```python
    def __init__(
        self,
        quantum_machine,
        local_oscillator: ILocalOscillator,
        config: dict,
    ):
        self._quantum_machine = quantum_machine
        self._local_oscillator = local_oscillator
        self._config = config
        self._stored_baseline: TraceResult | None = None
```

With:
```python
    def __init__(
        self,
        quantum_machine,
        local_oscillator: ILocalOscillator,
        config: dict,
        baseline_cache=None,
    ):
        self._quantum_machine = quantum_machine
        self._local_oscillator = local_oscillator
        self._config = config
        self._stored_baseline: TraceResult | None = None
        self._baseline_cache = baseline_cache
```

**Step 2: Update store_thru to also write to cache**

Replace:
```python
    # Run a sweep and store the result as a baseline reference
    def store_thru(self, settings: VNASettings) -> None:
        self._stored_baseline = self.sweep(settings)
```

With:
```python
    # Run a sweep and store the result as a baseline reference.
    # If a BaselineCache is attached, also persists to the cache DB.
    def store_thru(self, settings: VNASettings) -> None:
        self._stored_baseline = self.sweep(settings)
        if self._baseline_cache is not None:
            self._baseline_cache.store(
                self._stored_baseline.frequency_axis_hz,
                self._stored_baseline.power_dbm_averaged,
                self._stored_baseline.phase_radians_averaged,
            )
```

**Step 3: Update apply_baseline to use cache when available**

Replace the entire `apply_baseline` method:

```python
    # Subtract baseline from result.
    # If a BaselineCache is attached, retrieves an interpolated baseline
    # (works even if the frequency grid doesn't match the original store-thru).
    # Falls back to in-memory baseline with complex division if no cache.
    # Raises ValueError if neither cache nor in-memory baseline exists.
    def apply_baseline(self, result: TraceResult) -> TraceResult:
        if self._baseline_cache is not None:
            baseline_power, baseline_phase = self._baseline_cache.retrieve(
                result.frequency_axis_hz
            )
            corrected_power = result.power_dbm_averaged - baseline_power
            corrected_phase = result.phase_radians_averaged - baseline_phase
            corrected_power_per_sweep = result.power_dbm_per_sweep - baseline_power
            corrected_phase_per_sweep = result.phase_radians_per_sweep - baseline_phase

            return TraceResult(
                frequency_axis_hz=result.frequency_axis_hz,
                i_raw=result.i_raw,
                q_raw=result.q_raw,
                i_averaged=result.i_averaged,
                q_averaged=result.q_averaged,
                power_dbm_averaged=corrected_power,
                phase_radians_averaged=corrected_phase,
                power_dbm_per_sweep=corrected_power_per_sweep,
                phase_radians_per_sweep=corrected_phase_per_sweep,
                elapsed_seconds=result.elapsed_seconds,
                sampling_time_per_average=result.sampling_time_per_average,
            )

        if self._stored_baseline is None:
            raise ValueError("No baseline stored. Call store_thru() first.")

        baseline = self._stored_baseline

        # Fallback: in-memory complex division (original behavior)
        corrected_i_averaged, corrected_q_averaged = compute_baseline_corrected(
            result.i_averaged, result.q_averaged,
            baseline.i_averaged, baseline.q_averaged,
        )
        corrected_i_raw, corrected_q_raw = compute_baseline_corrected(
            result.i_raw, result.q_raw,
            baseline.i_averaged, baseline.q_averaged,
        )

        power_dbm_per_sweep = compute_power_dbm(corrected_i_raw, corrected_q_raw)
        phase_radians_per_sweep = compute_phase_radians(corrected_i_raw, corrected_q_raw)

        amplitude_all = np.sqrt(corrected_i_raw**2 + corrected_q_raw**2)
        power_linear_averaged = np.mean(amplitude_all**2 / 50.0, axis=0)
        power_dbm_averaged = 10.0 * np.log10(power_linear_averaged * 1000.0)
        phase_radians_averaged = compute_phase_radians(
            corrected_i_averaged, corrected_q_averaged
        )

        return TraceResult(
            frequency_axis_hz=result.frequency_axis_hz,
            i_raw=corrected_i_raw,
            q_raw=corrected_q_raw,
            i_averaged=corrected_i_averaged,
            q_averaged=corrected_q_averaged,
            power_dbm_averaged=power_dbm_averaged,
            phase_radians_averaged=phase_radians_averaged,
            power_dbm_per_sweep=power_dbm_per_sweep,
            phase_radians_per_sweep=phase_radians_per_sweep,
            elapsed_seconds=result.elapsed_seconds,
            sampling_time_per_average=result.sampling_time_per_average,
        )
```

**Step 4: Verify the module still imports**

Run: `uv run python -c "from vna.vna import VectorNetworkAnalyzer; print('OK')"`

**Step 5: Commit**

```bash
git add vna/vna.py
git commit -m "feat(vna): integrate BaselineCache into VectorNetworkAnalyzer"
```

---

### Task 5: Update module exports

**Files:**
- Modify: `vna/__init__.py`

**Step 1: Add BaselineCache to exports**

Replace the entire `vna/__init__.py`:
```python
# VNA module — OPX+-based Vector Network Analyzer for RF spectroscopy.
#
# SignalCoreLO is NOT exported here because it requires the sc5511a
# hardware driver. Import it directly: from vna.signalcore import SignalCoreLO

from vna.baseline_cache import BaselineCache
from vna.config import build_config
from vna.lo import ILocalOscillator
from vna.processing import compute_baseline_corrected, compute_phase_radians, compute_power_dbm
from vna.results import TraceResult
from vna.vna import VNASettings, VectorNetworkAnalyzer

__all__ = [
    "VectorNetworkAnalyzer",
    "VNASettings",
    "TraceResult",
    "ILocalOscillator",
    "BaselineCache",
    "build_config",
    "compute_power_dbm",
    "compute_phase_radians",
    "compute_baseline_corrected",
]
```

**Step 2: Verify import**

Run: `uv run python -c "from vna import BaselineCache; print('OK')"`

**Step 3: Commit**

```bash
git add vna/__init__.py
git commit -m "feat(vna): export BaselineCache from package"
```

---

### Task 6: Final integration verification

**Step 1: Full round-trip verification**

Run:
```bash
uv run python -c "
import numpy as np
from unittest.mock import MagicMock
from vna import VectorNetworkAnalyzer, VNASettings, BaselineCache, build_config

# Create cache
cache = BaselineCache('cache/test_integration.db')

# Manually store some fake baseline data
frequencies = np.linspace(5.9e9, 6.1e9, 200)
power = np.full(200, -25.0)
phase = np.full(200, 0.1)
cache.store(frequencies, power, phase)

# Create VNA with cache
vna = VectorNetworkAnalyzer(MagicMock(), MagicMock(), {}, baseline_cache=cache)

# Verify cache is accessible
coverage = cache.get_frequency_coverage()
print(f'Cache coverage: {coverage[0]/1e9:.3f} - {coverage[1]/1e9:.3f} GHz, {coverage[2]} pts')

# Verify retrieve works at a different grid
requested = np.linspace(5.95e9, 6.05e9, 50)
baseline_power, baseline_phase = cache.retrieve(requested)
print(f'Retrieved {len(baseline_power)} points, power ~{baseline_power.mean():.1f} dBm')

print('Integration OK')
"
```

**Step 2: Clean up**

Run: `rm -f cache/test_integration.db`

**Step 3: Commit any remaining files**

```bash
git status
# commit if anything is uncommitted
```
