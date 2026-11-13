import json
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field, model_validator

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("ORCHESTRATOR_DATA_DIR", ROOT / "data"))
CONFIG = Path(os.environ.get("ORCHESTRATOR_CONFIG", ROOT / "config.local.json"))
PROVIDERS = ("ollama", "openai_compatible", "deepseek")
PROFILE_FIELDS = ("model", "ollama_url", "external_base_url", "external_api_key_env", "deepseek_thinking")


class Server(BaseModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,40}$")
    name: str = Field(min_length=1, max_length=120)
    transport: Literal["stdio", "streamable_http"] = "stdio"
    command: str = ""
    args: list[str] = []
    url: str = ""
    env: dict[str, str] = {}  # values are names of environment variables, never secrets
    headers: dict[str, str] = {}  # same indirection for HTTP headers
    enabled: bool = True
    require_approval: bool = True

    @model_validator(mode="after")
    def valid_transport(self):
        if self.transport == "stdio" and not self.command:
            raise ValueError("stdio vyžaduje command")
        if self.transport == "streamable_http" and urlparse(self.url).scheme not in ("http", "https"):
            raise ValueError("HTTP transport vyžaduje http(s) URL")
        return self


class Settings(BaseModel):
    provider: Literal["ollama", "openai_compatible", "deepseek"] = "ollama"
    model: str = Field(default="qwen2.5:0.5b", min_length=1, max_length=120)
    ollama_url: str = "http://127.0.0.1:11434"
    external_base_url: str = "https://api.openai.com/v1"
    external_api_key_env: str = Field(default="OPENAI_API_KEY", pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    deepseek_thinking: bool = False
    system_prompt: str = "Jsi lokální asistent. Odpovídej česky."
    max_steps: int = Field(default=12, ge=1, le=40)
    approval_timeout: int = Field(default=300, ge=10, le=3600)
    servers: list[Server] = []

    @model_validator(mode="before")
    @classmethod
    def provider_defaults(cls, value):
        if isinstance(value, dict) and value.get("provider") == "deepseek":
            return {"model": "deepseek-flash", "external_base_url": "https://api.deepseek.com",
                    "external_api_key_env": "DEEPSEEK_API_KEY", **value}
        return value

    @model_validator(mode="after")
    def validate_settings(self):
        parsed = urlparse(self.ollama_url)
        if parsed.scheme != "http" or parsed.hostname not in ("localhost", "127.0.0.1", "::1") or parsed.username:
            raise ValueError("Ollama musí běžet na lokálním http://localhost nebo 127.0.0.1")
        if len({s.id for s in self.servers}) != len(self.servers):
            raise ValueError("ID MCP serverů musí být jedinečná")
        external = urlparse(self.external_base_url)
        if (external.scheme not in ("http", "https") or not external.hostname or external.username
                or external.password or external.query or external.fragment):
            raise ValueError("Externí API vyžaduje platnou základní URL bez hesla, query a fragmentu")
        if external.scheme == "http" and external.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError("Externí API musí používat HTTPS; HTTP je povolené jen pro localhost")
        return self


def load() -> Settings:
    path = CONFIG if CONFIG.exists() else ROOT / "config.example.json"
    return Settings.model_validate_json(path.read_text())


def save(settings: Settings):
    profiles = load_profiles()
    previous = load()
    profiles[previous.provider] = profile_values(previous)
    profiles[settings.provider] = profile_values(settings)
    profile_path = CONFIG.with_name("provider-profiles.local.json")
    profile_path.parent.mkdir(parents=True, exist_ok=True)
    profile_tmp = profile_path.with_suffix(".tmp")
    profile_tmp.write_text(json.dumps(profiles, ensure_ascii=False, indent=2) + "\n")
    profile_tmp.chmod(0o600)
    profile_tmp.replace(profile_path)
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings.model_dump(), ensure_ascii=False, indent=2) + "\n")
    tmp.chmod(0o600)
    tmp.replace(CONFIG)


def load_profiles():
    path = CONFIG.with_name("provider-profiles.local.json")
    return json.loads(path.read_text()) if path.exists() else {}


def profile_values(settings):
    return {field: getattr(settings, field) for field in PROFILE_FIELDS}


def for_provider(current: Settings, provider: str):
    if provider not in PROVIDERS:
        raise ValueError("Neznámý poskytovatel")
    if current.provider == provider:
        return current
    defaults = Settings(provider=provider, model="gpt-6-luna") if provider == "openai_compatible" else Settings(provider=provider)
    values = profile_values(defaults) | {key: value for key, value in load_profiles().get(provider, {}).items() if key in PROFILE_FIELDS}
    return Settings.model_validate(current.model_dump() | values | {"provider": provider})
