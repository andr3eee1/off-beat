from itertools import pairwise

import pytest
from offbeat_render.timeline import (
    MAX_LEN,
    MIN_SHOT,
    POSTER_LEN,
    ClipPlan,
    plan_cuts,
    plan_from,
    with_cuts,
    with_poster,
)

BARS = [i * 2.0 for i in range(20)]


def test_plan_cuts_from_the_nearest_downbeat_to_the_target_length():
    p = plan_cuts(BARS, start=9.1, target_len=8.0, min_shot=0)
    assert p.cuts == [10.0, 12.0, 14.0, 16.0, 18.0]
    assert p.frames == [0, 60, 120, 180, 240]
    assert p.segment_frames == [60] * 4


def test_plan_cuts_never_goes_over_max_len():
    p = plan_cuts(BARS, start=0.0, target_len=100.0, bars_per_cut=3)
    assert p.end - p.start <= MAX_LEN


def test_plan_cuts_too_short_fails():
    with pytest.raises(ValueError):
        plan_cuts(BARS, start=36.0, target_len=12.0)


def test_frames_do_not_drift():
    bars = [round(1.022 + i * 0.6667, 4) for i in range(40)]
    p = plan_cuts(bars, target_len=20.0)
    assert p.frames == [round((t - p.start) * 30) for t in p.cuts]


def test_plan_from_starts_at_or_before_and_falls_back_to_the_track_start():
    analysis = {"downbeats": BARS}
    assert plan_from(analysis, 9.9).start == 8.0
    assert plan_from(analysis, 37.0).start == 0.0


def test_with_cuts_keeps_forced_and_drops_extra_cuts_too_close():
    frame = ClipPlan([0.0, 2.0, 4.0])
    p = with_cuts(frame, forced=[2.0], extra=[0.05, 1.0, 1.95, 3.0], min_shot=0)
    assert p.cuts == [0.0, 1.0, 2.0, 3.0, 4.0]


def test_no_shot_is_shorter_than_min_shot():
    p = plan_cuts(BARS, start=0.0, target_len=12.0)
    assert p.cuts == [0.0, 4.0, 8.0, 12.0]
    fast = [i * 1.6 for i in range(30)]  # 150 bpm: 3 bars per shot
    assert all(b - a >= MIN_SHOT for a, b in pairwise(plan_cuts(fast).cuts))
    frame = ClipPlan([0.0, 12.0])
    assert with_cuts(frame, [], [2.0, 4.0, 6.0, 8.0, 10.0]).cuts == [0.0, 4.0, 8.0, 12.0]


@pytest.mark.parametrize(("bar", "want"), [(2.0, 2.0), (1.0, 2.0), (0.8, 1.6), (3.0, 3.0)])
def test_the_poster_starts_on_a_downbeat_near_two_seconds_from_the_end(bar, want):
    bars = [i * bar for i in range(40)]
    plan = plan_cuts(bars, 0.0, 12.0)
    got = with_poster(plan, bars)
    assert (got.start, got.end) == (plan.start, plan.end)
    poster = got.cuts[-2]
    assert poster in bars and got.end - poster == pytest.approx(want)
    if bar <= 2.0:
        assert POSTER_LEN[0] <= got.end - poster <= POSTER_LEN[1]
    # no shot before the poster gets shorter than MIN_SHOT
    assert all(b - a >= MIN_SHOT - 1e-9 for a, b in pairwise(got.cuts[:-1]))
    assert set(got.cuts[:-2]) <= set(plan.cuts)
