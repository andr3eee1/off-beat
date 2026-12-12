"""LLM copy with a fake Anthropic client: prompt, cleanup and fallbacks."""

import json
from types import SimpleNamespace

import jsonschema
from offbeat_api import copywriting, mock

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
        self.messages = self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        block = SimpleNamespace(type="tool_use", name="save_posts", input=self.answer)
        return SimpleNamespace(content=[block], stop_reason="tool_use")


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


def test_prompt_has_clip_context_and_forces_the_tool():
    client = FakeClient(good_answer())
    run(client, windows=WINDOWS)
    call = client.calls[0]
    assert call["tool_choice"] == {"type": "tool", "name": "save_posts"}
    text = call["messages"][0]["content"]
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
    fixed = copywriting.fixed_copy(CLIPS, "Nova", "Late Night")
    assert copy["clips"][CLIPS[0]["id"]] == fixed["clips"][CLIPS[0]["id"]]
    assert copy["clips"][CLIPS[9]["id"]] == fixed["clips"][CLIPS[9]["id"]]
    assert copy["clips"][CLIPS[1]["id"]]["caption"] == f"caption for {CLIPS[1]['id']}"
    ids = [e["clip_id"] for e in copy["calendar"]]
    assert sorted(ids) == [c["id"] for c in CLIPS]  # each clip exactly once
    assert max(e["day"] for e in copy["calendar"]) <= 14


def test_api_error_uses_fixed_copy():
    copy = run(FakeClient(error=TimeoutError("slow")))
    assert copy == copywriting.fixed_copy(CLIPS, "Nova", "Late Night")


def test_unusable_calendar_uses_fixed_plan():
    answer = good_answer()
    answer["calendar"] = "day 1: everything"
    copy = run(FakeClient(answer))
    assert copy["calendar"] == copywriting.fixed_copy(CLIPS, "Nova", "Late Night")["calendar"]
    assert copy["clips"][CLIPS[0]["id"]]["caption"] == f"caption for {CLIPS[0]['id']}"


def test_no_key_means_no_call(monkeypatch):
    monkeypatch.delenv("OFFBEAT_LLM", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    copy = copywriting.write_copy(CLIPS, ANALYSIS, artist_name="Nova")
    jsonschema.validate(as_status(copy), SCHEMA)
    assert copy == copywriting.fixed_copy(CLIPS, "Nova", None)


def test_long_caption_is_cut():
    answer = good_answer()
    answer["clips"][0]["caption"] = "word " * 200
    copy = run(FakeClient(answer))
    caption = copy["clips"][CLIPS[0]["id"]]["caption"]
    assert len(caption) <= copywriting.MAX_CAPTION + 3 and caption.endswith("...")
