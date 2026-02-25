# Cached Baselines with Continuous Interpolation — Design

## Problem

The current `store_thru()` records a baseline at a fixed frequency grid. If a subsequent
sweep uses a different frequency step or a shifted window, the arrays don't match and
baseline subtraction fails. Changing the frequency window also destroys the previous
store-thru data — you have to re-take it every time.

## Solution

A persistent SQLite cache (via SQLAlchemy) that stores baseline power and phase as a
function of frequency. On retrieval, the cached data is interpolated onto whatever
frequency grid is requested (cubic spline), then optionally smoothed (Savitzky-Golay
filter). Overlapping store-thru windows use "newer wins" — the most recent data at
each frequency replaces older data.

## Database

**Location:** `cache/baseline_store_thru.db` (created automatically if missing)

**Table: `baseline_points`**

| Column           | Type     | Notes                                      |
|------------------|----------|--------------------------------------------|
| `frequency_hz`   | Float PK | Primary key — newer store-thru overwrites   |
| `power_dbm`      | Float    | Baseline power in dBm                      |
| `phase_radians`  | Float    | Baseline phase in radians                  |
| `stored_at`      | DateTime | UTC timestamp of when this point was stored |

No migrations. Schema created via `Base.metadata.create_all()`. If schema needs to change,
the user deletes the DB file.

## BaselineCache class

**File:** `vna/baseline_cache.py`

```python
class BaselineCache:
    def __init__(self, database_path="cache/baseline_store_thru.db")
    def store(self, frequency_axis_hz, power_dbm, phase_radians)
    def retrieve(self, requested_frequencies_hz, savgol_window=0, savgol_polyorder=3)
    def clear(self)
    def get_frequency_coverage(self)
```

- `__init__` — Creates directory + DB if they don't exist. Sets up SQLAlchemy engine + session.
- `store` — Upserts rows (INSERT OR REPLACE) keyed on frequency. Timestamps with UTC now.
- `retrieve` — Queries all stored points, sorts by frequency, interpolates (cubic spline)
  onto the requested grid. If `savgol_window > 0`, applies SG filter after interpolation.
  Checks timestamps and prints yellow ANSI warning if any source points are older than 1 day.
  Returns `(power_dbm_baseline, phase_radians_baseline)` numpy arrays.
- `clear` — Deletes all rows.
- `get_frequency_coverage` — Returns `(min_freq, max_freq, num_points)` tuple.

## Baseline correction math

Subtraction in dB/radians space (not complex division):

```
power_corrected = power_measured - power_baseline    (dB subtraction)
phase_corrected = phase_measured - phase_baseline     (radians subtraction)
```

## VNA integration

- `VectorNetworkAnalyzer.__init__` gets optional `baseline_cache: BaselineCache | None = None`.
- `store_thru(settings)` — runs sweep, writes to cache (if present) AND in-memory baseline.
- `apply_baseline(result)` — if cache exists, retrieves interpolated baseline for
  `result.frequency_axis_hz`, subtracts from measured data. Falls back to in-memory
  baseline if no cache. Raises `ValueError` if neither exists.
- Existing in-memory-only behavior is fully preserved when `baseline_cache=None`.

## Staleness warning

When `retrieve()` finds source points older than 24 hours, prints one yellow warning:

```
⚠️ Baseline data includes points older than 1 day (oldest: 2026-02-24 10:15:00 UTC). Consider re-running store_thru().
```

Warn only — never auto-delete. User deletes the DB file manually for a fresh start.

## Dependencies

- `sqlalchemy` — needs to be added to pyproject.toml
- `scipy.interpolate.interp1d` — already available
- `scipy.signal.savgol_filter` — already available
