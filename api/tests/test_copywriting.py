"""LLM copy with a fake Gemini client: prompt, cleanup and fallbacks."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import jsonschema
import pytest
from offbeat_api import copywriting, demo, mock

SCHEMA = json.loads(
    (mock.REPO_ROOT / "contracts" / "job_status.schema.json").read_text(encoding="utf-8")
)
ANALYSIS = json.loads(
    (mock.REPO_ROOT / "contracts" / "mocks" / "audio_analysis.mock.json").read_text(
        encoding="utf-8"
    )
)
CLIPS = [
    {
        "id": f"job_x_c{i:02d}",
        "template": mock.TEMPLATES[i % 5],
        "url": f"/clips/job_x_c{i:02d}",
        "duration_sec": 12.0,
        "caption": "",
        "hashtags": [],
    }
    for i in range(1, 11)
]
WINDOWS = {"job_x_c01": (48.0, 60.0), "job_x_c02": (74.0, 86.0)}


class FakeClient:
    def __init__(self, answer=None, error=None):
        self.answer = answer
        self.error = error
        self.calls = []

    def generate(self, model, body):
        self.calls.append((model, body))
        if self.error:
            raise self.error
        return gemini_answer(json.dumps(self.answer))


def gemini_answer(text, stop="STOP"):
    parts = [{"text": "let me think", "thought": True}, {"text": text}]
    return {"candidates": [{"content": {"parts": parts}, "finishReason": stop}]}


def good_answer():
    return {
        "clips": [
            {
                "id": c["id"],
                "caption": f"caption for {c['id']}",
                "hashtags": ["#NewMusic", "fyp", "#house #music", "#fyp", "#late-night"],
            }
            for c in CLIPS
        ],
        "calendar": [
            {
                "day": 1 + i,
                "clip_id": c["id"],
                "platform": "tiktok" if i % 2 else "instagram_reels",
                "best_time": "9:30" if i == 0 else "19:00",
            }
            for i, c in enumerate(CLIPS)
        ],
    }


def as_status(copy):
    clips = [{**c, **copy["clips"][c["id"]]} for c in CLIPS]
    return {
        "id": "job_x",
        "status": "done",
        "progress": 100,
        "clips": clips,
        "calendar": copy["calendar"],
    }


def run(client, **kwargs):
    return copywriting.write_copy(
        CLIPS, ANALYSIS, artist_name="Nova", track_title="Late Night", client=client, **kwargs
    )


def fallback():
    return copywriting.fallback_copy(CLIPS, ANALYSIS, "Nova", "Late Night")


def test_llm_copy_fills_every_clip_and_validates():
    copy = run(FakeClient(good_answer()), windows=WINDOWS)
    status = as_status(copy)
    jsonschema.validate(status, SCHEMA)
    for clip in status["clips"]:
        assert clip["caption"] == f"caption for {clip['id']}"
        assert clip["hashtags"][:4] == ["#newmusic", "#fyp", "#housemusic", "#latenight"]
        assert "#nova" in clip["hashtags"] and "#latenight" in clip["hashtags"]
    assert sorted(e["clip_id"] for e in copy["calendar"]) == [c["id"] for c in CLIPS]
    assert copy["calendar"][0]["best_time"] == "09:30"


def test_prompt_has_clip_context_and_asks_for_json():
    client = FakeClient(good_answer())
    run(client, windows=WINDOWS)
    model, body = client.calls[0]
    assert model == "gemini-3.5-flash-lite"
    assert body["generationConfig"]["responseMimeType"] == "application/json"
    jsonschema.validate(good_answer(), body["generationConfig"]["responseJsonSchema"])
    text = body["contents"][0]["parts"][0]["text"]
    assert "Nova" in text and "Late Night" in text
    assert "Lights go down when the bass hits hard" in text  # lyric inside clip 1
    rows = json.loads(text.split("one calendar slot:\n", 1)[1])
    assert rows[0]["section"] == "chorus"
    assert rows[1]["has_drop"] is True and rows[0]["has_drop"] is False
    assert rows[1]["mood"] == "explosive"
    assert "section" not in rows[2]  # no window known


def test_missing_and_bad_items_fall_back_per_clip():
    answer = good_answer()
    answer["clips"] = answer["clips"][:7]  # model forgot 3 clips
    answer["clips"][0]["caption"] = "   "
    answer["calendar"] = answer["calendar"][:6] + [
        {"day": 20, "clip_id": CLIPS[6]["id"], "platform": "tiktok", "best_time": "19:00"},
        {"day": 3, "clip_id": "made_up", "platform": "tiktok", "best_time": "19:00"},
        {"day": 2, "clip_id": CLIPS[0]["id"], "platform": "youtube", "best_time": "late"},
    ]
    copy = run(FakeClient(answer))
    jsonschema.validate(as_status(copy), SCHEMA)
    plain = fallback()
    assert copy["clips"][CLIPS[0]["id"]] == plain["clips"][CLIPS[0]["id"]]
    assert copy["clips"][CLIPS[9]["id"]] == plain["clips"][CLIPS[9]["id"]]
    assert copy["clips"][CLIPS[1]["id"]]["caption"] == f"caption for {CLIPS[1]['id']}"
    ids = [e["clip_id"] for e in copy["calendar"]]
    assert sorted(ids) == [c["id"] for c in CLIPS]  # each clip exactly once
    assert max(e["day"] for e in copy["calendar"]) <= 14


def test_api_error_uses_fallback_copy():
    copy = run(FakeClient(error=TimeoutError("slow")))
    assert copy == fallback()


def test_unusable_calendar_uses_fallback_plan():
    answer = good_answer()
    answer["calendar"] = "day 1: everything"
    copy = run(FakeClient(answer))
    assert copy["calendar"] == fallback()["calendar"]
    assert copy["clips"][CLIPS[0]["id"]]["caption"] == f"caption for {CLIPS[0]['id']}"


def test_no_key_means_no_call(monkeypatch):
    monkeypatch.delenv("OFFBEAT_LLM", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", " ")
    copy = copywriting.write_copy(CLIPS, ANALYSIS, artist_name="Nova")
    jsonschema.validate(as_status(copy), SCHEMA)
    assert copy == copywriting.fallback_copy(CLIPS, ANALYSIS, "Nova")


def test_long_caption_is_cut():
    answer = good_answer()
    answer["clips"][0]["caption"] = "word " * 200
    copy = run(FakeClient(answer))
    caption = copy["clips"][CLIPS[0]["id"]]["caption"]
    assert len(caption) <= copywriting.MAX_CAPTION + 3 and caption.endswith("...")


@pytest.mark.parametrize(
    "response",
    [
        gemini_answer('{"clips": [{"id"', "MAX_TOKENS"),
        gemini_answer("[]"),
        {"candidates": [{"finishReason": "SAFETY"}]},
        {"promptFeedback": {"blockReason": "SAFETY"}},
    ],
)
def test_cut_or_blocked_answer_uses_fallback_copy(response):
    client = FakeClient()
    client.generate = lambda *_: response
    assert run(client) == fallback()


@pytest.fixture
def server(monkeypatch):
    """A local stand-in for the Gemini API: `replies` are sent in order."""

    class Handler(BaseHTTPRequestHandler):
        replies, seen = [], []

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.seen.append((self.path, self.headers["x-goog-api-key"], body))
            code, reply = self.replies.pop(0)
            self.send_response(code)
            self.end_headers()
            self.wfile.write(json.dumps(reply).encode())

        def log_message(self, *_):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    monkeypatch.setattr(copywriting, "API_URL", f"http://127.0.0.1:{httpd.server_port}")
    monkeypatch.setattr(copywriting, "RETRY_SEC", 0)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("OFFBEAT_LLM", raising=False)
    monkeypatch.delenv("OFFBEAT_LLM_MODEL", raising=False)
    yield Handler
    httpd.shutdown()
    httpd.server_close()


BUSY = (503, {"error": {"message": "model is overloaded"}})


def test_call_over_http_and_retry_when_busy(server):
    server.replies = [BUSY, (200, gemini_answer(json.dumps(good_answer())))]
    server.seen = []
    copy = run(None)
    assert copy["clips"][CLIPS[0]["id"]]["caption"] == f"caption for {CLIPS[0]['id']}"
    path, key, _ = server.seen[0]
    assert path == "/models/gemini-3.5-flash-lite:generateContent"
    assert key == "test-key" and len(server.seen) == 2


def test_refused_call_uses_fallback_and_does_not_log_the_key(server, caplog):
    for replies in ([BUSY, BUSY], [(400, {"error": {"message": "API key not valid"}})]):
        server.replies = list(replies)
        assert run(None) == fallback()
        assert not server.replies
    assert "model is overloaded" in caplog.text and "API key not valid" in caplog.text
    assert "test-key" not in caplog.text


def test_key_check_says_if_it_works(server, capsys, monkeypatch):
    monkeypatch.setattr(demo, "parse_env_file", lambda _: {})
    answer = good_answer()
    for i, clip in enumerate(answer["clips"], start=1):
        clip.update(id=f"c{i:02d}", caption="seara asta \U0001f525")
    server.replies = [(200, gemini_answer(json.dumps(answer))), (403, {})]
    assert copywriting.main() == 0
    assert "10 of 10 captions by the LLM" in capsys.readouterr().out
    assert copywriting.main() == 1
    assert "Gemini answered 403" in capsys.readouterr().out
    monkeypatch.setenv("OFFBEAT_LLM", "0")
    assert copywriting.main() == 1
