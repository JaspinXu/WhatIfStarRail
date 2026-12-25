import os
from contextlib import nullcontext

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


def test_a_service_said_to_be_free_is_given_a_free_model(monkeypatch):
    from types import SimpleNamespace as NS

    zhipu = model_setup.PROVIDERS["zhipu"]

    def client(listed):
        def models():
            if isinstance(listed, Exception):
                raise listed
            return [NS(id=m) for m in listed]
        return lambda *a, **kw: nullcontext(NS(models=NS(list=models)))

    # A paid model with almost the same name is offered, and never picked by itself.
    monkeypatch.setattr(model_setup, "_client", client(["glm-4.7-flashx", "glm-5.4", "glm-4.7-flash", "embedding-3"]))
    models, pick = model_setup.find_models("zhipu", "id.secret")
    assert pick == "glm-4.7-flash" and "glm-5.4" in models and "embedding-3" not in models
    monkeypatch.setattr(model_setup, "_client", client(["glm-4.7-flashx", "glm-4.5-flash"]))  # one was retired
    assert model_setup.find_models("zhipu", "id.secret")[1] == "glm-4.5-flash"
    # The service documents no model list: the names on its price list do, and the test message checks the key.
    # Its "no such API" (code 1222) is written down as a 400.
    for name, status in (("BadRequestError", 400), ("NotFoundError", 404)):
        no_list = type(name, (Exception,), {"status_code": status})
        monkeypatch.setattr(model_setup, "_client", client(no_list()))
        assert model_setup.find_models("zhipu", "id.secret") == (list(zhipu["free"]), "glm-4.7-flash")
    with pytest.raises(no_list):  # a service without free models still needs its list
        model_setup.find_models("deepseek", "sk")
    wrong_key = type("AuthenticationError", (Exception,), {"status_code": 401})
    monkeypatch.setattr(model_setup, "_client", client(wrong_key()))
    with pytest.raises(wrong_key):
        model_setup.find_models("zhipu", "id.secret")


def test_a_pasted_key_loses_what_came_along_unseen():
    assert model_setup.clean_key(" sk-1\u200b2\n3\ufeff ") == "sk-123"
    with pytest.raises(ValueError, match="别的字符"):
        model_setup.clean_key("密钥：sk-123")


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


def test_find_models_and_try_model_strip_reasoning_and_guard_empty_choices(monkeypatch):
    from types import SimpleNamespace

    captured = []

    class FakeClient:
        def __init__(self, reply, listed=()):
            self._reply = reply
            self._listed = listed
            self.models = SimpleNamespace(list=lambda: [SimpleNamespace(id=m) for m in self._listed])
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: self._reply))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(
        model_setup, "_client",
        lambda base, key, timeout=20.0, connect=10.0: (
            captured.append((base, timeout, connect))
            or FakeClient(None, ["text-embedding-3", "deepseek-chat", "deepseek-reasoner"])
        ),
    )
    models, pick = model_setup.find_models("deepseek", "sk-ok")
    assert models == ["deepseek-chat", "deepseek-reasoner"] and pick == "deepseek-chat"
    assert captured[-1] == ("https://api.deepseek.com", 12.0, 6.0)
    with pytest.raises(ValueError, match="先粘贴"):
        model_setup.find_models("deepseek", "  ")

    for reply, expected in [
        (SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="<think>思考</think>\n连接成功"))]), "连接成功"),
        (SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="推理中</think>OK"))]), "OK"),
        # Thought through the whole small budget: the model works, it just had no room to say so.
        (SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=""), finish_reason="length")]), ""),
    ]:
        monkeypatch.setattr(model_setup, "_client", lambda *a, reply=reply, **kw: FakeClient(reply))
        text, latency = model_setup.try_model("deepseek", "sk-ok", "deepseek-chat")
        assert text == expected and latency >= 0


def test_save_env_rejects_newlines_and_writes_atomically(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("OPENAI_API_KEY=old\n", encoding="utf-8")
    for bad in ("sk-good\nEVIL=1", "sk-good\rEVIL=1"):
        with pytest.raises(ValueError, match="换行"):
            model_setup.save_env({"OPENAI_API_KEY": bad}, env)
    assert env.read_text(encoding="utf-8") == "OPENAI_API_KEY=old\n"

    # A failure during os.replace leaves no temp file and keeps the original .env intact.
    monkeypatch.setattr(os, "replace", lambda src, dst: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        model_setup.save_env({"OPENAI_API_KEY": "sk-new"}, env)
    assert env.read_text(encoding="utf-8") == "OPENAI_API_KEY=old\n"
    assert list(tmp_path.iterdir()) == [env]


def test_model_setup_client_uses_short_connect_timeout():
    pytest.importorskip("openai")
    client = model_setup._client("https://api.deepseek.com", "sk-test", timeout=12.0, connect=6.0)
    try:
        assert (client.timeout.connect, client.timeout.read) == (6.0, 12.0)
    finally:
        client.close()


def test_a_service_that_answers_nothing_is_not_saved_over_a_working_one(tmp_path, monkeypatch):
    from types import SimpleNamespace as NS

    env = tmp_path / ".env"
    env.write_text("OPENAI_API_KEY=works\n", encoding="utf-8")
    store = StoryStore(tmp_path / "s.sqlite")
    for reply in (NS(choices=[]), NS(choices=[NS(message=NS(content="<think>嗯</think>"), finish_reason="stop")])):
        client = NS(chat=NS(completions=NS(create=lambda reply=reply, **kw: reply)))
        monkeypatch.setattr(model_setup, "_client", lambda *a, client=client, **kw: nullcontext(client))
        with pytest.raises(ValueError, match="没有返回正文"):
            model_setup.connect(store, "deepseek", "sk-new", "mute", env_path=env)
    assert env.read_text(encoding="utf-8") == "OPENAI_API_KEY=works\n" and not store.setting("model")


def test_a_saved_key_is_only_ever_sent_to_the_service_it_belongs_to(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-of-a")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://a.example/v1/")
    store, env, sent = StoryStore(tmp_path / "s.sqlite"), tmp_path / ".env", []
    monkeypatch.setattr(model_setup, "try_model", lambda provider, key, model, base="": sent.append(key) or ("好", 1))
    monkeypatch.setattr(model_setup, "save_env", lambda values, path=None: None)
    for provider, base in (("custom", "https://b.example/v1"), ("deepseek", "")):
        with pytest.raises(ValueError, match="密钥"):
            model_setup.connect(store, provider, "", "m", base, env_path=env)
    assert sent == []
    model_setup.connect(store, "custom", "", "m", "https://a.example/v1", env_path=env)  # same place: keep it
    assert sent == ["sk-of-a"]
    # The panel says 「已保存，留空就用原来的」 for the preset services too.
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.deepseek.com")
    model_setup.connect(store, "deepseek", "", "m", env_path=env)
    assert sent == ["sk-of-a", "sk-of-a"]


def test_another_service_needs_its_address_before_anything_is_sent(tmp_path, monkeypatch):
    monkeypatch.setattr(model_setup, "_client", lambda *a, **k: pytest.fail("a key was about to leave without an address"))
    with pytest.raises(ValueError, match="先填接口地址"):
        model_setup.connect(None, "custom", "sk-new", "some-model", "", tmp_path / ".env")


def test_a_service_that_wants_no_key_counts_as_connected(tmp_path, monkeypatch):
    for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "ASTRAL_OPENAI_MODEL"):
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)
    monkeypatch.setattr(model_setup, "try_model", lambda *a, **k: ("连接成功", 5))
    store = type("Store", (), {"save_setting": lambda *a: None})()
    model_setup.connect(store, "custom", "", "qwen3", "http://127.0.0.1:1234/v1", tmp_path / ".env")
    assert os.environ["OPENAI_API_KEY"] == model_setup.LOCAL_KEY


def test_pictures_and_embeddings_are_not_offered_for_conversation():
    listed = ["BAAI/bge-m3", "black-forest-labs/FLUX.1", "Kwai-Kolors/Kolors", "deepseek-ai/DeepSeek-V4", "dall-e-3"]
    assert model_setup.chat_models(listed) == ["deepseek-ai/DeepSeek-V4"]
