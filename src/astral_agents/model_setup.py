"""Connect a narrative model without editing files: pick a service, paste a key.

The key is checked with the service's model list (no tokens spent), a model is chosen
from what that key can use, one short reply proves it answers, and the settings go into
the project's ``.env``, which the assistant and the studio read at start. The key never
goes into the story database or an export, and is only sent to the service chosen here.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
import urllib.request
from pathlib import Path

from astral_agents.companion import _when_free, answer_text, clean_reply, request_extras
from astral_agents.env import PROJECT_ROOT, remember

# Services a player in China can sign up for and reach directly, plus a free local one.
# Model names change with every release, so the list comes from the service and ``prefer``
# only says which kind to pick (fast and cheap chat models first). ``free``: the models the
# service's price list gives away, best first. They are named here because the player was told
# it costs nothing, and because this service has no documented model list to look them up in.
PROVIDERS = {
    "deepseek": {"name": "DeepSeek", "tag": "推荐", "base_url": "https://api.deepseek.com",
                 "key_page": "https://platform.deepseek.com/api_keys", "prefer": ("flash", "chat", "pro"),
                 "note": "回答又快又好。DeepSeek 开放平台：手机号注册，先充值几块钱（能用很久），再到「API keys」里创建密钥。国内直连。"},
    "zhipu": {"name": "智谱 GLM", "tag": "免费", "base_url": "https://open.bigmodel.cn/api/paas/v4",
              "key_page": "https://bigmodel.cn/usercenter/proj-mgmt/apikeys", "prefer": ("flash",),
              "free": ("glm-4.7-flash", "glm-4.5-flash", "glm-4-flash-250414"),
              "note": "一分钱不花。智谱开放平台：手机号注册，创建密钥就能用，默认选免费的 GLM-4.7-Flash。用的人多时要排队，回答会慢一些。国内直连。"},
    "qwen": {"name": "通义千问", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
             "key_page": "https://help.aliyun.com/zh/model-studio/get-api-key",
             "prefer": ("qwen-plus", "qwen-flash", "qwen-turbo", "qwen"),
             "note": "阿里云百炼：用阿里云账号开通并实名，新用户每个模型送一份 90 天的免费额度，用完自动按量计费（可以在控制台设成用完即停）。国内直连。"},
    "ollama": {"name": "本机 Ollama", "base_url": "http://127.0.0.1:11434/v1", "key_page": "https://ollama.com/download",
               "prefer": ("qwen", "deepseek", "glm", "llama"), "local": True,
               "note": "免费、不用密钥，模型在你自己的电脑上跑（电脑越好越快）。先装好 Ollama，在它的窗口里下载一个模型（比如 qwen3）。"},
    "custom": {"name": "其他服务", "base_url": "", "key_page": "", "prefer": (),
               "note": "任何 OpenAI 兼容接口：填接口地址（通常以 /v1 结尾）和这个服务的密钥。"},
}
# Not for conversation: embeddings, speech, pictures and the like.
_NOT_CHAT = ("embed", "rerank", "tts", "asr", "whisper", "speech", "audio", "realtime", "image", "wanx",
             "ocr", "-vl", "omni", "moderation", "transcri", "paraformer", "cosyvoice", "sambert",
             "bge", "flux", "kolors", "dall-e", "stable-diffusion", "wan2", "sora", "veo")
LOCAL_KEY = "ollama"  # Ollama ignores the key, the SDK still wants one


def provider_of(base_url: str) -> str:
    """Which preset an endpoint belongs to ("custom" for anything else)."""
    base = (base_url or "").rstrip("/")
    for key, preset in PROVIDERS.items():
        if preset["base_url"] and preset["base_url"].rstrip("/") == base:
            return key
    return "custom"


def endpoint(provider: str, base_url: str = "") -> str:
    preset = PROVIDERS.get(provider, PROVIDERS["custom"])
    return (preset["base_url"] or base_url or "").strip().rstrip("/")


def chat_models(models: list[str]) -> list[str]:
    return [m for m in models if not any(word in m.casefold() for word in _NOT_CHAT)]


def pick_model(models: list[str], prefer=(), free=()) -> str:
    """The first model whose name holds the most preferred word, else the first one. Of a service
    with free models, one of those and no other: "glm-4.7-flashx" is a flash too, and is not free."""
    for name in free:
        if name in models:
            return name
    for word in prefer:
        for model in models:
            if word in model.casefold():
                return model
    return models[0] if models else ""


def ollama_models(timeout: float = 0.6) -> list[str] | None:
    """Models pulled into a local Ollama, or None when Ollama is not running."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=timeout) as reply:  # noqa: S310
            return [m["name"] for m in json.load(reply).get("models", [])]
    except (OSError, ValueError, KeyError):
        return None


def _client(base_url: str, key: str, timeout: float = 20.0, connect: float = 10.0):
    try:
        import openai
    except ImportError as exc:
        raise ValueError("缺少连接模型的组件：重新运行一次安装命令就能补上，故事不会丢。") from exc
    timeout_cls = getattr(openai, "Timeout", None)
    bound = timeout_cls(timeout, connect=min(connect, timeout)) if timeout_cls is not None else timeout
    return openai.OpenAI(api_key=key or LOCAL_KEY, base_url=base_url or None, timeout=bound, max_retries=0)


def clean_key(key: str) -> str:
    """A pasted key without what came along unseen: a web page or a chat can add zero-width characters."""
    key = re.sub(r"[\s\u200b-\u200f\u2060\ufeff]", "", key)
    if not key.isascii():
        raise ValueError("密钥里混进了别的字符：重新复制一次，只要密钥本身。")
    return key


def find_models(provider: str, key: str, base_url: str = "") -> tuple[list[str], str]:
    """(chat models this key can use, the one to pick). Raises the SDK's error if the key
    or the address is wrong: listing models costs nothing, so it is the check."""
    preset = PROVIDERS.get(provider, PROVIDERS["custom"])
    base, key = endpoint(provider, base_url), clean_key(key)
    if not preset.get("local") and not key:
        raise ValueError("先粘贴这个服务的密钥。")
    if provider == "custom" and not base:
        raise ValueError("先填接口地址，例如 https://api.example.com/v1。")
    free = list(preset.get("free", ()))
    with _client(base, key, timeout=12.0, connect=6.0) as client:
        try:
            listed = [m.id for m in client.models.list()]
        except Exception as exc:
            if not free or getattr(exc, "status_code", None) not in (400, 404, 405):
                raise
            listed = []  # no such list here (a 400 can say so too): the test message will tell whether the key works
    models = free + sorted(set(chat_models(listed)) - set(free))
    if not models:
        raise ValueError("这个服务没有返回可用的对话模型" + ("：先在 Ollama 的窗口里下载一个模型（比如 qwen3）。" if preset.get("local") else "。"))
    offered = [m for m in free if m in listed] or free  # one of them may have been retired
    return models, pick_model(models, preset["prefer"], offered)


def try_model(provider: str, key: str, model: str, base_url: str = "") -> tuple[str, int]:
    """One short reply from the model: (text, milliseconds). Reasoning models think first,
    so the token budget is generous; the reply asked for is a few characters."""
    base = endpoint(provider, base_url)
    started = time.perf_counter()
    with _client(base, clean_key(key), timeout=60.0, connect=10.0) as client:
        if not base and hasattr(client, "responses"):  # api.openai.com speaks the Responses API
            raw = client.responses.create(model=model, input="只回复：连接成功", max_output_tokens=400).output_text
        else:
            response = _when_free(
                client.chat.completions.create, model=model, max_tokens=400,
                messages=[{"role": "user", "content": "只回复：连接成功"}], **request_extras(base, model))
            raw = answer_text(response)
    return clean_reply(raw or "")[:40], round((time.perf_counter() - started) * 1000)


def saved_key(provider: str, base_url: str = "") -> str:
    """The key in use, if this is the service it belongs to: another one must never be sent it."""
    here, saved = endpoint(provider, base_url), os.getenv("OPENAI_BASE_URL", "").strip().rstrip("/")
    return os.getenv("OPENAI_API_KEY", "") if here == saved else ""


def connect(store, provider: str, key: str, model: str = "", base_url: str = "", env_path: Path | None = None):
    """Check the key, pick a model if none is given, get one reply, then save. Returns
    (model, reply, milliseconds). Nothing is saved unless the model answered."""
    preset = PROVIDERS.get(provider, PROVIDERS["custom"])
    if not endpoint(provider, base_url):  # the SDK would send the key to the service in use now
        raise ValueError("先填接口地址，例如 https://api.example.com/v1。")
    key = LOCAL_KEY if preset.get("local") else clean_key(key)
    if not key and provider != "custom" and not saved_key(provider, base_url):
        raise ValueError("先粘贴这个服务的密钥。")
    if not key:  # left empty: the saved key, but only for the address it was given for
        key = saved_key(provider, base_url)
        if not key and os.getenv("OPENAI_API_KEY"):
            raise ValueError("接口地址换了，请粘贴这个服务自己的密钥（不用密钥的服务随便填一个）。")
    model = model.strip() or find_models(provider, key, base_url)[1]
    reply, latency = try_model(provider, key, model, base_url)
    key = key or LOCAL_KEY  # it answered without one: with no key at all the panel counts as not connected
    save_env({"OPENAI_API_KEY": key, "OPENAI_BASE_URL": endpoint(provider, base_url), "ASTRAL_OPENAI_MODEL": model},
             env_path)
    store.save_setting("model", model)
    store.save_setting("protocol", "auto")
    return model, reply, latency


def save_env(values: dict[str, str], path: Path | None = None) -> Path:
    """Set ``KEY=value`` lines in .env (and in this process), keeping every other line.
    An empty value removes the setting."""
    for name, value in values.items():
        if "\r" in name or "\n" in name or "\r" in value or "\n" in value:
            raise ValueError("配置项不能包含换行符，请检查密钥或接口地址。")
    path = path or PROJECT_ROOT / ".env"
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.is_file() else [
        "# 星铁如果说的本机设置，由程序写入，也可以手动修改（不要提交到 Git）。"]
    done = set()
    kept = []
    for line in lines:
        name = line.split("=", 1)[0].removeprefix("export ").strip() if "=" in line and not line.lstrip().startswith("#") else ""
        if name in values:
            if values[name] and name not in done:
                kept.append(f"{name}={values[name]}")
            done.add(name)
            continue
        kept.append(line)
    kept += [f"{name}={value}" for name, value in values.items() if value and name not in done]
    content = "\n".join(kept) + "\n"
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, prefix=".env.", suffix=".tmp", delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(content)
        os.replace(temp_path, path)
    except BaseException:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise
    remember(values)
    return path
