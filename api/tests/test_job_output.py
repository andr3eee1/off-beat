"""The log of each job, and its files in the admin dashboard."""
# ruff: noqa: F811 (the fixtures of test_admin.py)

import json
import logging
import os
import sys
import threading

import pytest
from answers import check, fails
from fastapi.testclient import TestClient
from offbeat_api import framing, joblog, joboutput, main, pipeline
from offbeat_api.joblog import HIDDEN
from test_admin import BRIEF, anyone, client, held, restart, stages, wait_for  # noqa: F401
from test_pipeline import upload, wait_done


@pytest.fixture(autouse=True)
def no_env_file(monkeypatch, tmp_path_factory):
    """Not the .env of whoever runs the tests."""
    root = tmp_path_factory.mktemp("repo")
    monkeypatch.setattr(joblog, "REPO_ROOT", root)
    return root / ".env"


def names(client, job_id):
    files = check(client.get(f"/admin/jobs/{job_id}/output"), "job_output")["files"]
    return {f["name"]: f["kind"] for f in files}


def read(client, job_id, name, query=""):
    res = client.get(f"/admin/jobs/{job_id}/output/{name}{query}")
    assert res.status_code == 200, res.text
    return res.text


def test_files_of_a_job(client):
    job_id = upload(client).json()["id"]
    wait_done(client, job_id)
    main._runner.pool.shutdown()
    folder = main._runner.jobs[job_id].dir
    (folder / "framed" / "views").mkdir(parents=True, exist_ok=True)
    (folder / "framed" / "views" / "media_01.singer.mp4").write_bytes(bytes(range(100)))
    (folder / "job.json.tmp").write_text("half")  # not for anyone
    found = names(client, job_id)
    for name, kind in {
        "api.log": "log",
        "audio.log": "log",
        "render.log": "log",
        "analysis.json": "output",
        "media_tags.json": "output",
        "job.json": "record",
        "framed/views/media_01.singer.mp4": "media",
        "input/track.mp3": "media",
    }.items():
        assert found.pop(name) == kind
    assert set(found.values()) <= {"media"} and all(n.startswith("input/") for n in found)

    log = read(client, job_id, "api.log")
    for words in ("waiting in the queue", "analyzing took", "rendering started", "done after"):
        assert words in log
    assert json.loads(read(client, job_id, "job.json"))["id"] == job_id
    assert read(client, job_id, "audio.log", "?tail=2") == "line 298\nline 299\n"
    assert read(client, job_id, "audio.log").count("\n") == 300
    for bad in ("0", "-1", "x", "9999999999"):
        res = client.get(f"/admin/jobs/{job_id}/output/audio.log?tail={bad}")
        fails(res, 422, "invalid_input")

    video = f"/admin/jobs/{job_id}/output/framed/views/media_01.singer.mp4"
    res = client.get(video, headers={"Range": "bytes=10-19"})
    assert (res.status_code, res.content) == (206, bytes(range(10, 20)))
    assert res.headers["content-type"] == "video/mp4"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert client.head(video).headers["content-length"] == "100"


@pytest.mark.parametrize(
    "name",
    [
        "nope.log",
        "job.json.tmp",
        "clips",
        "input",
        "../../../offbeat.db",
        "..%2F..%2F..%2Foffbeat.db",
        "%2e%2e/%2e%2e/%2e%2e/offbeat.db",
        "input%2F..%2Fjob.json",
        "..%5C..%5Coffbeat.db",
        "input%5Ctrack.mp3",
        "%2Fetc%2Fpasswd",
        "C:%5CWindows%5Cwin.ini",
        "api.log%00",
        "API.LOG",
        "./api.log%20",
    ],
)
def test_other_names_do_not_exist(client, name):
    job_id = upload(client).json()["id"]
    wait_done(client, job_id)
    main._runner.pool.shutdown()  # so it does not write that file now
    path = main._runner.jobs[job_id].dir / "job.json.tmp"
    path.write_text("half")
    res = client.get(f"/admin/jobs/{job_id}/output/{name}")
    assert res.status_code == 404, res.text


def test_a_link_out_of_the_folder_is_not_listed(tmp_path):
    (tmp_path / "secret.txt").write_text("x")
    folder = tmp_path / "job"
    (folder / "input").mkdir(parents=True)
    try:
        (folder / "input" / "link.txt").symlink_to(tmp_path / "secret.txt")
    except OSError:
        pytest.skip("links are not allowed here")
    assert joboutput.find(folder) == []


def test_only_for_admins(client):
    job_id = upload(client).json()["id"]
    other = TestClient(main.app)
    for path in ("output", "output/api.log"):
        fails(other.get(f"/admin/jobs/{job_id}/{path}"), 401, "no_session")
    new = {"email": "u@x.test", "password": "a long password", "name": "U"}
    check(other.post("/auth/register", json=new), "user_answer", 201)
    for path in ("output", "output/api.log"):
        fails(other.get(f"/admin/jobs/{job_id}/{path}"), 403, "not_admin")
        fails(client.get(f"/admin/jobs/nope/{path}"), 404, "not_found")


def test_failure_retry_and_cancel_are_in_the_log(client, stages):
    stages.fail = True
    job_id = upload(client).json()["id"]
    wait_for(client, job_id, "failed")
    log = read(client, job_id, "api.log")
    assert "Traceback" in log and "RuntimeError: ffmpeg broke" in log

    stages.fail = False
    client.post(f"/admin/jobs/{job_id}/retry")
    wait_for(client, job_id, "done")
    assert "asked to try again" in read(client, job_id, "api.log")
    assert {"api.log", "attempt_2/render.log"} <= names(client, job_id).keys()

    [running, waiting] = held(client, stages, 2)
    for job in (waiting, running):
        client.post(f"/admin/jobs/{job}/cancel")
    stages.go.set()
    wait_for(client, running, "failed")
    main._runner.pool.shutdown()
    for job in (waiting, running):
        assert "cancelled by an admin" in read(client, job, "api.log")
    # each one only has its own lines
    assert waiting not in read(client, running, "api.log")


def test_brand_match(client):
    match_id = client.post("/brand/matches", data=BRIEF).json()["match_id"]
    main._matches.pool.shutdown()  # fails: there is no catalogue
    tracks = main._matches.matches[match_id].work / "tracks" / "song_1"
    tracks.mkdir(parents=True)
    (tracks / "cuts.log").write_text("cut\n")
    found = names(client, match_id)
    assert found == {
        "api.log": "log",
        "attempt_1/tracks/song_1/cuts.log": "log",
        "match.json": "record",
    }
    assert "parsing_brief took" in read(client, match_id, "api.log")
    assert read(client, match_id, "attempt_1/tracks/song_1/cuts.log") == "cut\n"


def test_old_jobs_have_their_other_files(client, monkeypatch):
    job_id = upload(client).json()["id"]
    wait_done(client, job_id)
    main._runner.pool.shutdown()
    (main._runner.jobs[job_id].dir / "api.log").unlink()
    restart(monkeypatch)
    found = names(client, job_id)
    assert "api.log" not in found and {"audio.log", "job.json"} <= found.keys()
    fails(client.get(f"/admin/jobs/{job_id}/output/api.log"), 404, "not_found")


# -- secrets -----------------------------------------------------------------------------

KEY = "gemini-test-0123456789"
PASSWORD = "p@ss/word-42"
SETTINGS = {
    "GEMINI_API_KEY": KEY,
    "ADMIN_INVITE_CODE": "first-admin-code",
    "DATABASE_URL": "postgresql://offbeat:p%40ss%2Fword-42@127.0.0.1/offbeat",
}


def test_no_secret_gets_out(client, stages, monkeypatch, no_env_file):
    no_env_file.write_text("SOMETHING_ELSE=only-in-the-file\nSTORAGE_DIR=./storage\n")
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    session = client.cookies["offbeat_session"]
    secrets = [*SETTINGS.values(), PASSWORD, "p%40ss%2Fword-42", "only-in-the-file", session]
    said = " ".join([*SETTINGS.values(), PASSWORD, "only-in-the-file"])
    said += f" offbeat_session={session}; AIza{'x' * 35} ./storage"

    def broken(audio, out, tick, lyrics):
        (out.parent / "audio.log").write_text(f"printed {said}\n")
        logging.getLogger("offbeat_api.copywriting").warning("refused: %s", said)
        raise pipeline.StageError(f"audio failed: {said}")

    monkeypatch.setattr(pipeline, "analyze_track", broken)
    job_id = upload(client).json()["id"]
    wait_for(client, job_id, "failed")
    main._runner.pool.shutdown()
    folder = main._runner.jobs[job_id].dir
    texts = {name: read(client, job_id, name) for name in ("api.log", "audio.log", "job.json")}
    texts["api.log on disk"] = (folder / "api.log").read_text(encoding="utf-8")
    texts["job.json on disk"] = (folder / "job.json").read_text(encoding="utf-8")
    texts["detail"] = client.get(f"/admin/jobs/{job_id}").text
    texts["public"] = client.get(f"/jobs/{job_id}").text
    for where, text in texts.items():
        assert HIDDEN in text, where
        for secret in (*secrets, "AIzaxxx"):
            assert secret not in text, (where, secret)
    assert "./storage" in texts["api.log"]  # an ordinary setting


def test_commands_do_not_get_the_secrets(monkeypatch, tmp_path, no_env_file):
    no_env_file.write_text("SOMETHING_ELSE=only-in-the-file\n")
    for name, value in {**SETTINGS, "SOMETHING_ELSE": "only-in-the-file"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("HF_TOKEN", "for-the-models")
    code = "import json,os; print(json.dumps(dict(os.environ)))"
    out = pipeline.run_stage([sys.executable, "-c", code], tmp_path / "x.log", lambda: None)
    env = json.loads(out)
    assert not {*SETTINGS, "SOMETHING_ELSE"} & env.keys()
    assert env["HF_TOKEN"] == "for-the-models" and "PATH" in {n.upper() for n in env}


def test_short_values_hide_nothing(monkeypatch):
    monkeypatch.setenv("SOME_TOKEN", "a")
    assert joblog.hide("a cat") == "a cat"


# -- the log itself ----------------------------------------------------------------------


class Something:
    def __init__(self, folder, n):
        self.id, self.dir = f"job_{n}", folder / str(n)
        self.dir.mkdir()


def test_threads_write_to_their_own_job(tmp_path, capsys):
    jobs = [Something(tmp_path, n) for n in range(4)]
    log = logging.getLogger("offbeat_api.framing")

    def work(job):
        with joblog.about(job):
            inner = threading.Thread(target=joblog.carry(lambda: log.info("inside %s", job.id)))
            inner.start()
            inner.join()

    threads = [threading.Thread(target=work, args=(j,)) for j in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    log.info("about nobody")
    for job in jobs:
        text = (job.dir / "api.log").read_text()
        assert text.endswith(f"INFO framing: inside {job.id}\n") and text.count("\n") == 1
    assert "about nobody" in capsys.readouterr().err  # the service log has everything


def test_framing_warnings_reach_the_job(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFBEAT_FACES", "1")

    def broken():
        raise RuntimeError("no model")

    job = Something(tmp_path, 1)
    with joblog.about(job):
        framing.frame_media([tmp_path / "a.jpg"], tmp_path / "framed", broken)
    assert "no face search in a.jpg: no model" in (job.dir / "api.log").read_text()


def test_a_deleted_job_is_not_made_again(tmp_path):
    job = Something(tmp_path, 1)
    os.rmdir(job.dir)
    with joblog.about(job):
        logging.getLogger("offbeat_api").warning("late")
    assert not job.dir.exists()


def test_long_files_are_cut(tmp_path, monkeypatch):
    monkeypatch.setattr(joboutput, "MAX_TEXT", 100)
    path = tmp_path / "x.log"
    path.write_bytes(b"".join(b"line %03d\n" % n for n in range(100)))
    first, *rest = joboutput.read_text(path).splitlines()
    assert first.startswith("[truncated") and "900 bytes" in first
    assert rest == [f"line {n:03d}" for n in range(90, 100)] or rest[-1] == "line 099"
    assert joboutput.read_text(path, 2) == "line 098\nline 099\n"
    path.write_text("")
    assert joboutput.read_text(path) == ""
