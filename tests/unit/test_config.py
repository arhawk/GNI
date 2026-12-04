from gni.analysis.deepseek import chat_completions_url
from gni.core.config import Settings, get_settings


def test_settings_defaults():
    # Explicit LLM fields so a local OpenCode .env cannot poison defaults.
    s = Settings(
        llm_api_key="",
        llm_provider="deepseek",
        llm_base_url="https://api.deepseek.com",
        llm_model="deepseek-chat",
    )  # type: ignore[call-arg]
    assert s.env == "dev"
    assert s.timezone == "UTC"
    assert s.llm_provider == "deepseek"
    assert s.llm_base_url == "https://api.deepseek.com"
    assert s.llm_model == "deepseek-chat"
    assert s.daily_article_limit == 500


def test_get_settings_cached():
    get_settings.cache_clear()
    a = get_settings()
    b = get_settings()
    assert a is b
    get_settings.cache_clear()


def test_chat_completions_url_normalizes_opencode_and_deepseek_bases():
    assert (
        chat_completions_url("https://opencode.ai/inference/openai/v1")
        == "https://opencode.ai/inference/openai/v1/chat/completions"
    )
    assert (
        chat_completions_url("https://api.deepseek.com")
        == "https://api.deepseek.com/chat/completions"
    )
    assert (
        chat_completions_url("https://opencode.ai/inference/openai/v1/chat/completions")
        == "https://opencode.ai/inference/openai/v1/chat/completions"
    )
