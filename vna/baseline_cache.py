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
# Primary key on frequency_hz means merge() gives "newer wins" behavior.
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
