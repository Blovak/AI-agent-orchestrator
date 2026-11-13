"""Provider adapters. Stored history has provider-neutral tool calls and IDs."""
import json
import os
import re
import uuid
from pathlib import Path

from .config import Settings


def save_key(directory: Path, settings: Settings, key: str):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = directory / "model-key.json"
    tmp = directory / "model-key.tmp"
    # Open with private permissions before writing any secret bytes.
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.chmod(tmp, 0o600)
    with os.fdopen(fd, "w") as file:
        json.dump({"base_url": settings.external_base_url.rstrip("/"), "key": key}, file)
    tmp.replace(path)


def get_key(directory: Path, settings: Settings):
    value = os.environ.get(settings.external_api_key_env, "")
    if value:
        return value
    path = directory / "model-key.json"
    if path.exists():
        data = json.loads(path.read_text())
        if data["base_url"] == settings.external_base_url.rstrip("/"):
            return data["key"]
    return ""


def normalize(message):
    if message.get("role") != "assistant":
        raise ValueError("Model vrátil neplatnou roli zprávy")
    result = {"role": "assistant", "content": message.get("content") or ""}
    if message.get("thinking"):
        result["thinking"] = message["thinking"]
    if message.get("reasoning_content") is not None:
        result["reasoning_content"] = message["reasoning_content"]
    if message.get("tool_calls"):
        result["tool_calls"] = [{"id": call.get("id") or "call_" + uuid.uuid4().hex,
                                 "type": "function", "function": {"name": call["function"]["name"],
                                 "arguments": call["function"]["arguments"]}}
                                for call in message["tool_calls"]]
    return result


def wire_messages(messages, external, deepseek=False):
    """Translate both old Ollama history and new neutral history for either API."""
    output = []
    pending = []
    for index, message in enumerate(messages):
        item = {"role": message["role"], "content": message.get("content") or ""}
        if message.get("tool_calls"):
            pending = []
            calls = []
            for number, call in enumerate(message["tool_calls"]):
                call_id = call.get("id") or f"history_{index}_{number}"
                fn = call["function"]
                args = fn["arguments"]
                pending.append((call_id, fn["name"]))
                calls.append({"id": call_id, "type": "function", "function": {"name": fn["name"], "arguments":
                    (args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)) if external else
                    (json.loads(args) if isinstance(args, str) else args)}})
            item["tool_calls"] = calls
        if message["role"] == "tool":
            matching = next((p for p in pending if p[0] == message.get("tool_call_id")), None)
            matching = matching or next((p for p in pending if p[1] == message.get("tool_name")), None)
            if not matching:
                raise ValueError("Výsledek nástroje nemá odpovídající volání v historii")
            pending.remove(matching)
            item["tool_call_id" if external else "tool_name"] = matching[0] if external else matching[1]
        if not external and message.get("thinking"):
            item["thinking"] = message["thinking"]
        if deepseek and message["role"] == "assistant":
            # DeepSeek requires this field when continuing tool-calling reasoning turns.
            item["reasoning_content"] = message.get("reasoning_content") or ""
        output.append(item)
    return output


def token_usage(data, external):
    """Provider counts include context/cache and reasoning; never add them twice."""
    source = (data.get("usage") or {}) if external else data
    if not isinstance(source, dict):
        source = {}
    def count(name):
        value = source.get(name)
        return value if type(value) is int and value >= 0 else None
    incoming = count("prompt_tokens" if external else "prompt_eval_count")
    outgoing = count("completion_tokens" if external else "eval_count")
    total = count("total_tokens") if external else None
    if total is None and incoming is not None and outgoing is not None:
        total = incoming + outgoing
    return {"input_tokens": incoming, "output_tokens": outgoing, "total_tokens": total}


async def chat(client, settings, directory, messages, tools, log):
    external = settings.provider != "ollama"
    payload = {"model": settings.model, "messages": wire_messages(messages, external, settings.provider == "deepseek"), "stream": False}
    if tools:
        payload["tools"] = tools
        # These GPT-6 Chat Completions models reject function tools with their
        # default reasoning effort. Other providers/models keep their defaults.
        if settings.provider == "openai_compatible" and re.fullmatch(r"gpt-6-(?:luna|sol)(?:-\d{4}-\d{2}-\d{2})?", settings.model):
            payload["reasoning_effort"] = "none"
    if not external:
        payload["options"] = {"temperature": 0}
    elif settings.provider == "deepseek":
        payload["thinking"] = {"type": "enabled" if settings.deepseek_thinking else "disabled"}
    url = (settings.external_base_url.rstrip("/") + "/chat/completions") if external else settings.ollama_url.rstrip("/") + "/api/chat"
    key = get_key(directory, settings) if external else ""
    headers = {"Authorization": "Bearer " + key} if key else {}
    # Authorization never enters the audit or settings response.
    request_id = uuid.uuid4().hex
    log("llm.request", payload | {"provider": settings.provider, "endpoint": url, "request_id": request_id})
    response = await client.post(url, json=payload, headers=headers)
    body = response.text.replace(key, "[API KEY REDACTED]") if key else response.text
    try:
        data = json.loads(body)
    except ValueError:
        data = {}
    usage = token_usage(data if isinstance(data, dict) else {}, external)
    log("llm.response", {"status": response.status_code, "body": body, "provider": settings.provider, "model": settings.model,
                         "request_id": request_id, "usage": usage})
    if response.is_error:
        error = data.get("error") if isinstance(data, dict) else None
        detail = error.get("message") if isinstance(error, dict) else error
        raise RuntimeError(f"Model {settings.model}: HTTP {response.status_code} — {str(detail or response.reason_phrase)[:2000]}")
    data = json.loads(body)
    return normalize(data["choices"][0]["message"] if external else data["message"])
