import os

import pytest

from astral_agents import model_setup
from astral_agents.companion import StoryStore, configured_model, model_ready


def test_the_model_is_picked_from_what_the_key_can_use():
    listed = ["deepseek-v4-pro", "deepseek-v4-flash", "text-embedding-3", "qwen-vl-max", "qwen-plus", "qwen-tts"]
    chat = model_setup.chat_models(listed)
    assert chat == ["deepseek-v4-pro", "deepseek-v4-flash", "qwen-plus"]
    assert model_setup.pick_model(chat, model_setup.PROVIDERS["deepseek"]["prefer"]) == "deepseek-v4-flash"
    assert model_setup.pick_model(chat, model_setup.PROVIDERS["qwen"]["prefer"]) == "qwen-plus"
    assert model_setup.pick_model(["a", "b"], ()) == "a" and model_setup.pick_model([], ("x",)) == ""


def test_an_endpoint_is_matched_back_to_its_service():
    assert model_setup.provider_of("https://api.deepseek.com/") == "deepseek"
    assert model_setup.provider_of("https://dashscope.aliyuncs.com/compatible-mode/v1") == "qwen"
    assert model_setup.provider_of("https://soclaas.example/v1") == "custom"
    assert model_setup.endpoint("custom", " https://x.example/v1/ ") == "https://x.example/v1"
    assert model_setup.endpoint("ollama", "ignored") == "http://127.0.0.1:11434/v1"


def test_saving_settings_keeps_the_rest_of_the_env_file(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# mine\nOPENAI_API_KEY=old\nWHATIF_BRIDGE_TOKEN=keep-me\nOPENAI_BASE_URL=https://old/v1\n",
                   encoding="utf-8")
    for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "ASTRAL_OPENAI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    model_setup.save_env({"OPENAI_API_KEY": "new", "OPENAI_BASE_URL": "", "ASTRAL_OPENAI_MODEL": "m1"}, env)
    assert env.read_text(encoding="utf-8").splitlines() == [
        "# mine", "OPENAI_API_KEY=new", "WHATIF_BRIDGE_TOKEN=keep-me", "ASTRAL_OPENAI_MODEL=m1"]
    assert os.environ["OPENAI_API_KEY"] == "new" and "OPENAI_BASE_URL" not in os.environ
    fresh = tmp_path / "new" / ".env"
    fresh.parent.mkdir()
    model_setup.save_env({"ASTRAL_OPENAI_MODEL": "m2"}, fresh)
    assert fresh.read_text(encoding="utf-8").splitlines()[-1] == "ASTRAL_OPENAI_MODEL=m2"


def test_connecting_saves_only_after_the_model_answered(tmp_path, monkeypatch):
    for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "ASTRAL_OPENAI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    store = StoryStore(tmp_path / "setup.sqlite")
    env = tmp_path / ".env"
    sent = []
    monkeypatch.setattr(model_setup, "find_models", lambda provider, key, base="": (["deepseek-v4-flash"], "deepseek-v4-flash"))

    def answer(provider, key, model, base=""):
        sent.append((provider, key, model, model_setup.endpoint(provider, base)))
        if key == "bad":
            raise ValueError("密钥无效")
        return "连接成功", 812

    monkeypatch.setattr(model_setup, "try_model", answer)
    with pytest.raises(ValueError):
        model_setup.connect(store, "deepseek", "bad", env_path=env)
    assert not env.exists() and not model_ready(store)

    model, reply, latency = model_setup.connect(store, "deepseek", " sk-good ", env_path=env)
    assert (model, reply, latency) == ("deepseek-v4-flash", "连接成功", 812)
    assert sent[-1] == ("deepseek", "sk-good", "deepseek-v4-flash", "https://api.deepseek.com")
    assert "OPENAI_API_KEY=sk-good" in env.read_text(encoding="utf-8")
    assert model_ready(store) and configured_model(store) == "deepseek-v4-flash"

    # A local Ollama needs no key; the SDK is given a placeholder.
    model_setup.connect(store, "ollama", "", "qwen3", env_path=env)
    assert sent[-1] == ("ollama", model_setup.LOCAL_KEY, "qwen3", "http://127.0.0.1:11434/v1")
