import socket
from pathlib import Path

import pytest
from offbeat_api import demo


def args(*argv):
    return demo.parse_args(list(argv))


def test_parse_env_file():
    text = """
# comment
GEMINI_API_KEY=sk-123
export STORAGE_DIR="./my storage"
QUOTED='a # b'
TRAILING=value # note
EMPTY=
not a line
"""
    assert demo.parse_env_file(text) == {
        "GEMINI_API_KEY": "sk-123",
        "STORAGE_DIR": "./my storage",
        "QUOTED": "a # b",
        "TRAILING": "value",
        "EMPTY": "",
    }


def test_build_env_shell_wins_and_paths_resolve():
    env = demo.build_env(
        {"GEMINI_API_KEY": "shell", "VIRTUAL_ENV": "/x"},
        {"GEMINI_API_KEY": "file", "STORAGE_DIR": "./storage", "OPENAI_API_KEY": ""},
        args(),
    )
    assert env["GEMINI_API_KEY"] == "shell"
    assert "OPENAI_API_KEY" not in env
    assert "VIRTUAL_ENV" not in env
    assert Path(env["STORAGE_DIR"]) == (demo.REPO_ROOT / "storage").resolve()
    assert env["NEXT_PUBLIC_API_URL"] == "http://localhost:8000"
    assert "OFFBEAT_PIPELINE" not in env


def test_build_env_mock_and_public_host():
    env = demo.build_env(
        {}, {"NEXT_PUBLIC_API_URL": "http://old:1"}, args("--mock", "--public-host", "10.0.0.5")
    )
    assert env["OFFBEAT_PIPELINE"] == "mock"
    assert env["NEXT_PUBLIC_API_URL"] == "http://10.0.0.5:8000"
    kept = demo.build_env({}, {"NEXT_PUBLIC_API_URL": "http://old:1"}, args())
    assert kept["NEXT_PUBLIC_API_URL"] == "http://old:1"


def fake_which(available):
    return lambda name: f"/bin/{name}" if name in available else None


def test_find_pnpm_falls_back():
    assert demo.find_pnpm(fake_which({"pnpm", "corepack"})) == ["/bin/pnpm"]
    assert demo.find_pnpm(fake_which({"corepack"})) == ["/bin/corepack", "pnpm"]
    assert demo.find_pnpm(fake_which({"npx"}))[:2] == ["/bin/npx", "--yes"]
    assert demo.find_pnpm(fake_which(set())) is None


def test_check_tools_lists_everything_missing():
    with pytest.raises(demo.DemoError) as e:
        demo.check_tools({}, mock=False, which=fake_which({"node"}))
    msg = str(e.value)
    assert "uv" in msg and "pnpm" in msg and "ffmpeg" in msg and "node 20+" not in msg
    tools = demo.check_tools({}, mock=True, which=fake_which({"uv", "node", "pnpm"}))
    assert tools == {"uv": ["/bin/uv"], "pnpm": ["/bin/pnpm"]}


def test_setup_installs_the_vibe_model_only_with_a_catalogue(tmp_path):
    tools = {"uv": ["uv"], "pnpm": ["pnpm"]}
    env = {"STORAGE_DIR": str(tmp_path)}
    assert demo.setup_steps(tools, env, dev=True)[0][1] == ["uv", "sync"]
    (tmp_path / "catalogue").mkdir()
    (tmp_path / "catalogue" / "catalogue.json").write_text("{}")
    assert demo.setup_steps(tools, env, dev=True)[0][1] == ["uv", "sync", "--extra", "vibe"]


def test_setup_steps():
    tools = {"uv": ["uv"], "pnpm": ["pnpm"]}
    steps = demo.setup_steps(tools, {}, dev=False)
    labels = [s[0] for s in steps]
    assert labels[-1] == "web: pnpm build"
    audio = next(s for s in steps if s[0].startswith("audio"))
    assert audio[1] == ["uv", "sync", "--extra", "lyrics"]
    dev_steps = demo.setup_steps(tools, {"OFFBEAT_LYRICS": "0"}, dev=True)
    assert "web: pnpm build" not in [s[0] for s in dev_steps]
    assert next(s for s in dev_steps if s[0].startswith("audio"))[1] == ["uv", "sync"]


def test_commands():
    tools = {"uv": ["uv"], "pnpm": ["pnpm"]}
    cmd = demo.api_cmd(tools, "127.0.0.1", 8000)
    assert cmd[:2] == ["uv", "run"] and "offbeat_api.main:app" in cmd and cmd[-1] == "8000"
    assert demo.web_cmd(tools, "0.0.0.0", 3000, dev=False) == [
        "pnpm",
        "start",
        "-p",
        "3000",
        "-H",
        "0.0.0.0",
    ]
    assert demo.web_cmd(tools, "127.0.0.1", 3000, dev=True)[1] == "dev"


def test_port_free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        port = s.getsockname()[1]
        assert not demo.port_free(port)


def test_main_reports_missing_tools(monkeypatch, capsys):
    monkeypatch.setattr(demo.shutil, "which", lambda name: None)
    monkeypatch.delenv("OFFBEAT_UV", raising=False)
    assert demo.main(["--skip-setup"]) == 1
    assert "missing tools" in capsys.readouterr().out
