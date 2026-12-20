"""模型出口闸门（local_only / allow_remote / deny）的单元测试。"""

from __future__ import annotations

import pytest

from parallax.config import Settings, check_llm_egress
from parallax.domain.errors import ConfigurationError
from parallax.infra.llm_openai_compat import OpenAICompatClient


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434/v1",
        "http://127.0.0.1:8000/v1",
        "http://127.1.2.3:8000/v1",
        "http://[::1]:11434/v1",
    ],
)
def test_local_only_allows_loopback(url: str) -> None:
    check_llm_egress(url, "local_only")


@pytest.mark.parametrize(
    "url",
    [
        "https://api.openai.com/v1",
        "https://api.deepseek.com/v1",
        "http://192.168.1.10:8000/v1",
        "not-a-url",
    ],
)
def test_local_only_rejects_non_loopback(url: str) -> None:
    with pytest.raises(ConfigurationError) as excinfo:
        check_llm_egress(url, "local_only")
    assert "local_only" in str(excinfo.value)


def test_default_policy_is_local_only_and_env_can_enable_remote(monkeypatch) -> None:
    monkeypatch.delenv("PARALLAX_LLM_EGRESS", raising=False)
    monkeypatch.delenv("PARALLAX_LLM_EGRESS_POLICY", raising=False)
    assert Settings(_env_file=None).llm_egress_policy == "local_only"

    monkeypatch.setenv("PARALLAX_LLM_EGRESS", "allow_remote")
    settings = Settings(_env_file=None)
    assert settings.llm_egress_policy == "allow_remote"
    check_llm_egress("https://api.deepseek.com/v1", settings.llm_egress_policy)


def test_client_rejects_remote_before_network_and_hides_key() -> None:
    settings = Settings(
        _env_file=None,
        llm_api_key="sk-very-secret-xyz",
        llm_base_url="https://api.deepseek.com/v1",
    )
    with pytest.raises(ConfigurationError) as excinfo:
        OpenAICompatClient(settings)
    message = str(excinfo.value)
    assert "sk-very-secret-xyz" not in message
    assert "api.deepseek.com" in message


def test_deny_blocks_even_loopback() -> None:
    with pytest.raises(ConfigurationError):
        check_llm_egress("http://127.0.0.1:11434/v1", "deny")


def test_allow_remote_permits_remote() -> None:
    check_llm_egress("https://api.deepseek.com/v1", "allow_remote")
