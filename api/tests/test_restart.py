"""Jobs after a restart: a second Pipeline on the same storage folder."""

import io
import json
import threading
import time

import pytest
from offbeat_api import main, pipeline
from test_pipeline import fake_analyze, fake_render, make_client, upload, wait_done


class Calls:
    """Fake audio and render stages that count, and can hang like a stopped server."""

    def __init__(self):
        self.analyzed = 0
        self.rendered = 0
        self.hang_in = None
        self.reached = threading.Event()
        self.release = threading.Event()

    def maybe_hang(self, stage):
        if self.hang_in == stage:
            self.reached.set()
            self.release.wait(20)
            raise RuntimeError("old server is gone")

    def analyze(self, audio, out, tick, lyrics):
        self.analyzed += 1
        self.maybe_hang("analyzing")
        return fake_analyze(audio, out, tick)

    def render(self, *args):
        self.rendered += 1
        self.maybe_hang("rendering")
        return fake_render(*args)


@pytest.fixture
def calls(monkeypatch):
    calls = Calls()
    monkeypatch.setenv("OFFBEAT_FACES", "0")
    monkeypatch.setattr(pipeline, "analyze_track", calls.analyze)
    monkeypatch.setattr(pipeline, "render_clips", calls.render)
    yield calls
    calls.release.set()


def stop_during(calls, stage, client, tmp_path):
    """Start a job, "stop the server" inside `stage` and return the job id.

    The old pipeline can no longer save, as if its process was gone."""
    calls.hang_in = stage
    job_id = upload(client).json()["id"]
    assert calls.reached.wait(10)
    main._runner.save_job = lambda job: None
    calls.hang_in = None
    return job_id


def test_finished_job_answers_the_same_after_a_restart(calls, monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path)
    before = wait_done(client, upload(client).json()["id"])
    wait_saved(tmp_path, before["id"], "done")

    client = make_client(monkeypatch, tmp_path)
    assert client.get(f"/jobs/{before['id']}").json() == before
    assert client.get(before["clips"][3]["url"]).content == bytes([3]) * 500
    assert client.get(before["export_zip_url"]).status_code == 200
    assert (calls.analyzed, calls.rendered) == (1, 1)


@pytest.mark.parametrize("stage,analyzed", [("analyzing", 2), ("rendering", 1)])
def test_interrupted_job_continues_when_asked(calls, monkeypatch, tmp_path, stage, analyzed):
    job_id = stop_during(calls, stage, make_client(monkeypatch, tmp_path), tmp_path)

    client = make_client(monkeypatch, tmp_path)
    time.sleep(0.2)
    assert main._runner.jobs[job_id].status == "queued"  # nobody asked yet
    body = wait_done(client, job_id)
    assert body["status"] == "done", body["error"]
    assert len(body["clips"]) == 10
    assert calls.analyzed == analyzed  # a finished analysis is not repeated
    assert "attempt_2" in str(main._runner.clip_path(body["clips"][0]["id"]))


def test_new_upload_does_not_wait_for_a_forgotten_job(calls, monkeypatch, tmp_path):
    stop_during(calls, "rendering", make_client(monkeypatch, tmp_path), tmp_path)
    client = make_client(monkeypatch, tmp_path)
    assert wait_done(client, upload(client).json()["id"])["status"] == "done"
    assert calls.rendered == 2


def test_job_is_given_up_after_too_many_restarts(calls, monkeypatch, tmp_path):
    job_id = stop_during(calls, "analyzing", make_client(monkeypatch, tmp_path), tmp_path)
    path = tmp_path / "storage" / "jobs" / job_id / "job.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**state, "attempt": pipeline.MAX_ATTEMPTS}), encoding="utf-8")

    client = make_client(monkeypatch, tmp_path)
    body = client.get(f"/jobs/{job_id}").json()
    assert body["status"] == "failed" and "upload it again" in body["error"]
    assert calls.analyzed == 1


def test_broken_or_incomplete_folders_are_skipped(calls, monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path)
    done = wait_done(client, upload(client).json()["id"])
    wait_saved(tmp_path, done["id"], "done")
    jobs = tmp_path / "storage" / "jobs"
    (jobs / "job_bad").mkdir()
    (jobs / "job_bad" / "job.json").write_text("{", encoding="utf-8")
    (jobs / "job_empty").mkdir()
    next((jobs / done["id"] / "clips").iterdir()).unlink()

    client = make_client(monkeypatch, tmp_path)
    assert main._runner.jobs == {}
    assert client.get(f"/jobs/{done['id']}").status_code == 404
    assert wait_done(client, upload(client).json()["id"])["status"] == "done"


def test_job_finishes_even_if_its_state_cannot_be_saved(calls, monkeypatch, tmp_path):
    client = make_client(monkeypatch, tmp_path)

    def full_disk(*_, **__):
        raise OSError("disk full")

    job = main._runner.create(("a.mp3", io.BytesIO(b"x")), [("a.jpg", io.BytesIO(b"x"))])
    wait_done(client, job.id)
    monkeypatch.setattr(pipeline.Path, "replace", full_disk)
    assert wait_done(client, upload(client).json()["id"])["status"] == "done"


def wait_saved(tmp_path, job_id, status):
    """`done` is visible a moment before it is on disk."""
    path = tmp_path / "storage" / "jobs" / job_id / "job.json"
    for _ in range(100):
        if json.loads(path.read_text(encoding="utf-8"))["status"] == status:
            return
        time.sleep(0.02)
    raise AssertionError("not saved")
