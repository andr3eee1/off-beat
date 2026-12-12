import pytest


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    """Tests never call the real LLM, even with ANTHROPIC_API_KEY set locally."""
    monkeypatch.setenv("OFFBEAT_LLM", "0")
