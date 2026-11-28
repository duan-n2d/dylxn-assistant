from de_assistant.config import Settings
from de_assistant.llm.factory import get_llm_client
from de_assistant.llm.mock import MockLLM
from de_assistant.llm.ollama import OllamaLLM


def test_settings_include_ollama_timeout() -> None:
    settings = Settings()

    assert settings.ollama_timeout == 600.0


def test_get_llm_client_mock() -> None:
    client = get_llm_client("mock")

    assert isinstance(client, MockLLM)


def test_get_llm_client_ollama() -> None:
    client = get_llm_client("ollama")

    assert isinstance(client, OllamaLLM)


def test_get_llm_client_invalid_provider() -> None:
    try:
        get_llm_client("unknown")
        raise AssertionError("Expected ValueError")
    except ValueError as exc:
        assert "Unsupported LLM provider" in str(exc)


def test_get_llm_client_openai_requires_key(monkeypatch) -> None:
    from de_assistant.config import settings

    monkeypatch.setattr(settings, "openai_api_key", "")
    try:
        get_llm_client("openai")
        raise AssertionError("Expected ValueError")
    except ValueError as exc:
        assert "OPENAI_API_KEY" in str(exc)


def test_get_llm_client_openai(monkeypatch) -> None:
    from de_assistant.config import settings
    from de_assistant.llm.openai_compat import OpenAICompatLLM

    monkeypatch.setattr(settings, "openai_api_key", "k")
    assert isinstance(get_llm_client("openai"), OpenAICompatLLM)
