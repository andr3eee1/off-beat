"""The `subtitles` switch: from the form to the audio command."""

import json

import pytest
from offbeat_api import main, mock, pipeline
from people import mock_client
from test_pipeline import fake_analyze, fake_render, make_client, wait_done

FILES = [
    ("audio", ("a.mp3", b"ID3", "audio/mpeg")),
    ("media", ("a.jpg", b"\xff\xd8fake", "image/jpeg")),
]


@pytest.fixture
def asked(monkeypatch):
    """Whether each analysis was asked for lyrics, and each render for subtitles."""
    calls = []

    def analyze(audio, out, tick, lyrics):
        calls.append(lyrics)
        return fake_analyze(audio, out, tick)

    def render(*args):
        calls.append(args[-1])
        return fake_render(*args)

    monkeypatch.setenv("OFFBEAT_FACES", "0")
    monkeypatch.setattr(pipeline, "analyze_track", analyze)
    monkeypatch.setattr(pipeline, "render_clips", render)
    return calls


@pytest.mark.parametrize(
    ("form", "lyrics"), [({}, True), ({"subtitles": "true"}, True), ({"subtitles": "false"}, False)]
)
def test_choice_reaches_both_stages(asked, monkeypatch, tmp_path, form, lyrics):
    client = make_client(monkeypatch, tmp_path)
    job_id = client.post("/jobs", files=FILES, data=form).json()["id"]
    assert len(wait_done(client, job_id)["clips"]) == 10
    assert asked == [lyrics, lyrics]


@pytest.mark.parametrize("mode", ["mock", "real"])
def test_other_values_are_422(asked, monkeypatch, tmp_path, mode):
    client = make_client(monkeypatch, tmp_path)
    monkeypatch.setenv("OFFBEAT_PIPELINE", mode)
    monkeypatch.setattr(main, "store", mock.MockStore())
    if mode == "mock":
        client = mock_client()
    assert client.post("/jobs", files=FILES, data={"subtitles": "maybe"}).status_code == 422
    assert client.post("/jobs", files=FILES, data={"subtitles": "false"}).status_code == 202
    main._runner.pool.shutdown()  # so the job does not run into the next test


def test_choice_survives_a_restart(asked, monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path)
    job_id = client.post("/jobs", files=FILES, data={"subtitles": "false"}).json()["id"]
    wait_done(client, job_id)
    main._runner.pool.shutdown()  # so its state is saved
    path = tmp_path / "storage" / "jobs" / job_id / "job.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    stopped = {**state, "status": "analyzing", "analysis": None, "clips": [], "files": {}}
    path.write_text(json.dumps(stopped), encoding="utf-8")
    wait_done(make_client(monkeypatch, tmp_path), job_id)
    assert asked == [False] * 4

    del state["subtitles"]  # a job from before the switch
    path.write_text(json.dumps(state), encoding="utf-8")
    make_client(monkeypatch, tmp_path)
    assert main._runner.jobs[job_id].subtitles is True


@pytest.mark.parametrize(
    ("setting", "lyrics", "whisper"),
    [("1", True, True), ("1", False, False), ("0", True, False)],
)
def test_audio_command(monkeypatch, tmp_path, setting, lyrics, whisper):
    commands = []
    monkeypatch.setenv("OFFBEAT_LYRICS", setting)
    monkeypatch.setattr(pipeline, "run_stage", lambda cmd, log, tick: commands.append(cmd))
    monkeypatch.setattr(pipeline, "uv_bin", lambda: "uv")
    out = tmp_path / "analysis.json"
    out.write_text("{}")
    pipeline.analyze_track(tmp_path / "a.mp3", out, lambda: None, lyrics)
    assert ("lyrics" in commands[0], "--no-lyrics" in commands[0]) == (whisper, not whisper)


@pytest.mark.parametrize("subtitles", [True, False])
def test_render_command(monkeypatch, tmp_path, subtitles):
    commands = []
    monkeypatch.setattr(pipeline, "run_stage", lambda cmd, log, tick: commands.append(cmd) or "{}")
    monkeypatch.setattr(pipeline, "uv_bin", lambda: "uv")
    paths = [tmp_path / n for n in ("a.json", "a.mp3")]
    rest = (tmp_path / "clips", lambda: None, tmp_path / "t", None, subtitles)
    pipeline.render_clips(*paths, [], *rest)
    assert ("--no-subtitles" in commands[0]) == (not subtitles)
