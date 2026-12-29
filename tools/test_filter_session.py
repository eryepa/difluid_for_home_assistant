"""Filter (pour-over) brew behaviour in BrewSession, storage and sensors."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from custom_components.difluid_microbalance.brew_detect import (  # noqa: E402
    Plateau,
)
from custom_components.difluid_microbalance.brew_session import (  # noqa: E402
    BrewMeasurement,
    BrewSession,
)
from custom_components.difluid_microbalance.number import (  # noqa: E402
    MeasuredYieldNumber,
)
from custom_components.difluid_microbalance.sensor import BREW_SENSORS  # noqa: E402


def _session() -> BrewSession:
    session = BrewSession(MagicMock(), None, "difluid_microbalance.filter-test")
    session._store = MagicMock()
    session._save = lambda: None
    return session


def _plateau(
    value: float,
    t: float,
    duration: float,
    steps: tuple[float, ...],
    timer: float = 0.0,
) -> Plateau:
    return Plateau(
        value=value,
        t_start=t,
        t_end=t + duration,
        rise_seconds=3.0,
        steps=steps,
        timer_seconds=timer,
        timer_started_at=t + 2.0 if timer > 0 else None,
    )


def _filter_stream(session: BrewSession, liquid: bool = True) -> None:
    session._on_plateau(_plateau(15.0, 100.0, 12.0, (15.0,)))
    session._on_plateau(
        _plateau(
            92.1,
            160.0,
            220.0,
            (47.1, 47.6, 254.1, 92.1),
            timer=229.0,
        )
    )
    if liquid:
        session._on_plateau(_plateau(215.0, 400.0, 51.0, (215.3, 215.0)))


def test_filter_fixture_flow_and_measurement() -> None:
    session = _session()
    _filter_stream(session)

    pair = session.last_pair
    assert pair is not None
    assert pair.kind == "filter"
    assert pair.dose == 15.0
    assert pair.water_g == 254.1
    assert pair.bloom_g is not None and 47.0 <= pair.bloom_g <= 48.0
    assert pair.timer_seconds == 229.0
    assert pair.yield_g == 215.0
    assert pair.yield_source == "measured"
    assert round(pair.ratio, 1) == 14.3
    assert pair.pour_seconds == 229.0
    assert session.brew_count == 1
    assert session.totals.total_dose_g == 15.0

    assert session.last_dose is not None and session.last_dose.kind == "filter"
    assert session.last_yield is not None and session.last_yield.kind == "filter"
    assert session.last_yield.value == 254.1
    assert session.last_yield.water_g == 254.1
    assert session.last_yield.timer_seconds == 229.0

    point = session.record_measurement(0.66)
    assert point is not None
    assert point.kind == "filter"
    assert point.yield_source == "measured"
    assert point.dose == 15.0
    assert point.yield_g == 215.0
    assert point.ext == 9.46
    assert round(point.ratio, 2) == 14.33
    assert point.seconds == 229.0

    anchor = session.current_brew()
    assert anchor is not None and anchor.kind == "filter"
    assert anchor.yield_source == "measured"

    attrs_desc = next(d for d in BREW_SENSORS if d.key == "last_extraction")
    attrs = attrs_desc.attrs_fn(session)
    assert attrs["kind"] == "filter"
    assert attrs["water"] == 254.1
    assert attrs["bloom"] == pair.bloom_g
    assert attrs["timer"] == 229.0
    assert attrs["points"][-1][-1] == "filter"
    assert len(attrs["points"][-1]) == 9

    dose_desc = next(d for d in BREW_SENSORS if d.key == "last_dose")
    dose_attrs = dose_desc.attrs_fn(session)
    assert dose_attrs["kind"] == "filter"
    assert "timer" in dose_attrs and "water" in dose_attrs and "bloom" in dose_attrs

    assert session.filter_yield_stats.samples == 1
    assert session.filter_yield_stats.retention == 2.0


def test_skipped_liquid_is_estimated_and_manual_yield_replaces_it() -> None:
    session = _session()
    _filter_stream(session, liquid=False)

    pair = session.last_pair
    assert pair is not None and pair.kind == "filter"
    assert pair.yield_source == "estimated"
    assert pair.yield_g == 224.1
    assert session.filter_yield_stats.samples == 0

    point = session.record_measurement(0.66)
    assert point is not None
    assert point.kind == "filter"
    assert point.yield_source == "estimated"
    assert point.yield_g == 224.1

    updated = session.set_measured_yield(215.0)
    assert updated is not None
    assert updated.yield_g == 215.0
    assert updated.yield_source == "manual"
    assert updated.ext == 9.46
    assert session.last_pair is not None
    assert session.last_pair.yield_g == 215.0
    assert session.last_pair.yield_source == "manual"


def test_measured_liquid_does_not_change_the_k2_estimate() -> None:
    session = _session()
    _filter_stream(session)  # includes a 215 g liquid weighing
    session._on_plateau(_plateau(15.0, 600.0, 12.0, (15.0,)))
    session._on_plateau(
        _plateau(
            92.1,
            660.0,
            220.0,
            (46.1, 105.8, 170.3, 226.1, 92.1),
            timer=120.0,
        )
    )
    pair = session.last_pair
    assert pair is not None and pair.kind == "filter"
    assert pair.water_g == 226.1
    assert pair.bloom_g == 46.1
    assert pair.yield_source == "estimated"
    assert pair.yield_g == 196.1
    assert session.filter_yield_stats.retention == 2.0


def test_liquid_arriving_after_a_measurement_updates_that_point() -> None:
    session = _session()
    _filter_stream(session, liquid=False)
    point = session.record_measurement(0.66)
    assert point is not None
    assert point.yield_source == "estimated"

    session._on_plateau(_plateau(215.0, 400.0, 51.0, (215.3, 215.0)))

    assert len(session.measurements) == 1
    point = session.measurements[0]
    assert point.kind == "filter"
    assert point.yield_source == "measured"
    assert point.yield_g == 215.0
    assert point.ext == 9.46
    assert session.last_pair is not None
    assert session.last_pair.yield_g == 215.0


def test_filter_state_survives_snapshot_and_restart() -> None:
    session = _session()
    _filter_stream(session)
    session.record_measurement(0.66)
    snapshot = session._snapshot()
    assert snapshot["filter_yield"]["samples"] == 1
    assert snapshot["last_pair"]["kind"] == "filter"
    assert snapshot["measurements"][-1]["kind"] == "filter"

    restored = _session()
    restored.last_pair = restored._restore(
        __import__(
            "custom_components.difluid_microbalance.brew_detect",
            fromlist=["BrewPair"],
        ).BrewPair,
        snapshot,
        "last_pair",
    )
    stats = restored._restore_filter_yield(snapshot)
    restored.measurements = restored._restore_measurements(snapshot)
    assert restored.last_pair is not None
    assert restored.last_pair.kind == "filter"
    assert restored.last_pair.water_g == 254.1
    assert stats.samples == 1
    assert restored.measurements[-1].kind == "filter"
    assert restored.measurements[-1].ext == 9.46


def test_legacy_measurements_without_kind_are_classified_by_tds() -> None:
    stored = {
        "measurements": [
            {
                "at": 100.0,
                "dose": 18.0,
                "yield_g": 37.0,
                "tds": 10.13,
                "ext": 20.82,
                "measured_at": 200.0,
                "seconds": 20.0,
            },
            {
                "at": 300.0,
                "dose": 15.0,
                "yield_g": None,
                "tds": 0.66,
                "ext": None,
                "measured_at": 400.0,
                "seconds": None,
            },
        ]
    }
    restored = BrewSession._restore_measurements(stored)
    assert [m.kind for m in restored] == ["espresso", "filter"]

    session = _session()
    legacy_filter = {
        "at": session._to_wall_clock(512.0),
        "dose": 15.0,
        "yield_g": None,
        "tds": 0.66,
        "ext": None,
        "measured_at": session._to_wall_clock(520.0),
        "seconds": None,
    }
    session.measurements = BrewSession._restore_measurements(
        {"measurements": [legacy_filter]}
    )
    session._on_plateau(_plateau(15.0, 500.0, 12.0, (15.0,)))
    session._on_plateau(
        _plateau(92.1, 560.0, 220.0, (47.1, 47.6, 254.1, 92.1), timer=229.0)
    )
    session._on_plateau(_plateau(215.0, 800.0, 51.0, (215.3, 215.0)))

    latest = session.measurements[-1]
    assert latest.kind == "filter"
    assert latest.yield_g == 215.0
    assert latest.ext == 9.46
    assert latest.dose == 15.0


def test_todays_measurement_16_gets_filter_kind_and_manual_yield() -> None:
    stored = {
        "measurements": [
            {
                "at": 1798445394.3,
                "dose": 15.0,
                "yield_g": None,
                "tds": 0.66,
                "ext": None,
                "measured_at": 1798445901.9,
                "seconds": None,
            }
        ]
    }
    session = _session()
    session.measurements = BrewSession._restore_measurements(stored)
    assert session.last_measurement is not None
    assert session.last_measurement.kind == "filter"

    updated = session.set_measured_yield(215.0)
    assert updated is not None
    assert updated.kind == "filter"
    assert updated.yield_source == "manual"
    assert updated.yield_g == 215.0
    assert updated.ext == 9.46
    assert round(updated.ratio, 1) == 14.3


def test_measured_yield_control_accepts_filter_volumes() -> None:
    control = MeasuredYieldNumber.__new__(MeasuredYieldNumber)
    assert control.native_max_value == 600


def test_espresso_pair_stays_espresso() -> None:
    session = _session()
    session._on_plateau(_plateau(18.0, 100.0, 12.0, (18.0,)))
    session._on_plateau(_plateau(37.0, 160.0, 25.0, (37.0,), timer=0.0))
    pair = session.last_pair
    assert pair is not None
    assert pair.kind == "espresso"
    point = session.record_measurement(10.67)
    assert point is not None and point.kind == "espresso"
    assert point.yield_source is None
