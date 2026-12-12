from itertools import pairwise
from pathlib import Path

import pytest
from conftest import ANALYSIS, frame_rgb, needs_ffmpeg, probe
from offbeat_render.templates import make, registry, render, with_poster
from offbeat_render.templates.behind_the_scenes import DEFAULT_CAPTIONS
from offbeat_render.timeline import MIN_SHOT


def test_pov_lyrics_starts_on_the_downbeat_before_the_hook_lyric():
    clip = make("pov_lyrics", ANALYSIS)
    assert clip.plan.start == 16.0
    assert [ly["text"] for ly in clip.info["lyrics"]][:2] == ["line 3", "line 4"]
    assert clip.info["lyrics"][0]["first_frame"] == 30  # 17 s


def test_karaoke_words_turn_in_order():
    clip = make("karaoke", ANALYSIS, start=9.0)
    assert clip.plan.start == 8.0
    words = [w["first_frame"] for line in clip.info["lyrics"] for w in line["words"]]
    assert words == sorted(words) and len(words) >= 4


def test_photo_dump_cuts_on_downbeats_never_too_close():
    clip = make("photo_dump", ANALYSIS, beats_per_photo=1)
    cuts = clip.plan.cuts
    assert all(b - a >= MIN_SHOT for a, b in zip(cuts, cuts[1:], strict=False))
    assert set(cuts) <= set(ANALYSIS["downbeats"])


def test_drop_transition_puts_a_cut_and_the_hard_punch_on_the_drop():
    clip = make("drop_transition", ANALYSIS)
    f = clip.info["drop_frame"]
    assert clip.info["drop"] == 28.0
    assert f in clip.plan.frames and clip.punches[f] > max(
        (p for k, p in clip.punches.items() if k != f), default=0
    )
    frames = clip.plan.frames
    assert all(b - a >= MIN_SHOT * 30 - 1 for a, b in pairwise(frames))


def test_behind_the_scenes_captions_fit_live_footage_too():
    clip = make("behind_the_scenes", ANALYSIS)
    assert clip.plan.start == 8.0
    assert len(clip.info["captions"]) == len(clip.plan.segment_frames)
    assert not any("studio" in c or "take" in c for c in DEFAULT_CAPTIONS)


def test_make_ignores_options_a_template_does_not_take():
    assert make("base", ANALYSIS, pov="x", start=4.0).plan.start == 4.0
    with pytest.raises(ValueError):
        make("nope", ANALYSIS)


@needs_ffmpeg
@pytest.mark.parametrize("name", sorted(registry()))
def test_every_template_renders(assets, tmp_path, name):
    clip = make(name, ANALYSIS)
    out = render(clip, assets / "track.wav", [assets / "photo.png"], tmp_path / f"{name}.mp4")
    assert out["template"] == name
    info = probe(Path(out["path"]))
    assert (info["width"], info["height"]) == (1080, 1920)
    assert info["frames"] == clip.plan.total_frames


@needs_ffmpeg
def test_drop_flash_lands_on_the_drop_frame(assets, tmp_path):
    clip = make("drop_transition", ANALYSIS)
    out = Path(
        render(clip, assets / "track.wav", [assets / "photo.png"], tmp_path / "d.mp4")["path"]
    )
    f = clip.info["drop_frame"]
    before, flash = frame_rgb(out, f - 2, 0.5, 0.9), frame_rgb(out, f, 0.5, 0.9)
    assert max(before) - min(before) < 30  # gray build-up
    assert min(flash) > 200  # white


def test_a_clip_never_becomes_only_the_poster():
    clip = make("base", ANALYSIS, target_len=8.0)
    assert with_poster(clip, ANALYSIS).poster
    lone = make("base", {**ANALYSIS, "downbeats": [0.0, 8.0]}, target_len=8.0)
    assert len(lone.plan.cuts) == 2
    assert not with_poster(lone, {"downbeats": []}).poster
