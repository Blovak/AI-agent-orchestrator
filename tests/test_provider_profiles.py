import json
import stat

from fastapi.testclient import TestClient

from orchestrator import config
from orchestrator.agent import Run
from orchestrator.app import create_app
from orchestrator.config import Settings
from orchestrator.models import delete_key, get_key, migrate_keys, save_key
from test_orchestrator import auth


def test_keys_survive_provider_and_endpoint_changes(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    a = Settings(provider="openai_compatible", external_base_url="https://one.example/v1")
    b = Settings(provider="openai_compatible", external_base_url="https://two.example/v1")
    d = Settings(provider="deepseek")
    save_key(tmp_path, a, "first-secret")
    save_key(tmp_path, b, "second-secret")
    save_key(tmp_path, d, "deepseek-secret")
    assert get_key(tmp_path, a) == "first-secret"
    assert get_key(tmp_path, b) == "second-secret"
    assert get_key(tmp_path, d) == "deepseek-secret"
    assert get_key(tmp_path, a.model_copy(update={"provider":"deepseek"})) == ""
    delete_key(tmp_path, b)
    assert get_key(tmp_path, b) == ""
    assert get_key(tmp_path, a) == "first-secret"
    assert get_key(tmp_path, d) == "deepseek-secret"
    assert stat.S_IMODE((tmp_path / "model-key.json").stat().st_mode) == 0o600


def test_legacy_key_migrates_without_overwrite(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    path = tmp_path / "model-key.json"
    path.write_text(json.dumps({"base_url":"https://api.openai.com/v1","key":"old-key"}))
    settings = Settings(provider="openai_compatible")
    migrate_keys(tmp_path, settings)
    assert json.loads(path.read_text())["version"] == 2
    assert get_key(tmp_path, settings) == "old-key"
    save_key(tmp_path, Settings(provider="deepseek"), "new-key")
    assert get_key(tmp_path, settings) == "old-key"
    assert get_key(tmp_path, Settings(provider="deepseek")) == "new-key"


def test_provider_profiles_restore_model_url_key_and_global_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    app = create_app(tmp_path / "data")
    with TestClient(app) as client:
        auth(client)
        first = client.put("/api/provider",json={"provider":"openai_compatible"}).json()
        first.update(model="remembered-openai",external_base_url="https://one.example/v1",system_prompt="Global instruction",max_steps=7)
        client.put("/api/settings",json=first).raise_for_status()
        client.put("/api/model/key",json={"key":"openai-secret"}).raise_for_status()
        second = client.put("/api/provider",json={"provider":"deepseek"}).json()
        assert second["external_base_url"] == "https://api.deepseek.com"
        assert second["system_prompt"] == "Global instruction"
        second.update(model="remembered-deepseek",deepseek_thinking=True,external_base_url="https://deepseek.example/v1")
        client.put("/api/settings",json=second).raise_for_status()
        client.put("/api/model/key",json={"key":"deepseek-secret"}).raise_for_status()
        restored = client.put("/api/provider",json={"provider":"openai_compatible"}).json()
        assert restored["model"] == "remembered-openai"
        assert restored["external_base_url"] == "https://one.example/v1"
        assert restored["max_steps"] == 7
        assert restored["servers"] == first["servers"]
        assert get_key(tmp_path / "data", Settings(**restored)) == "openai-secret"
        profiles = client.get("/api/providers")
        assert profiles.json()["openai_compatible"]["key_configured"]
        assert profiles.json()["deepseek"]["key_configured"]
        assert "openai-secret" not in profiles.text
        assert "deepseek-secret" not in client.get("/api/settings").text
        client.delete("/api/model/key").raise_for_status()
        assert not client.get("/api/providers").json()["openai_compatible"]["key_configured"]
        assert client.get("/api/providers").json()["deepseek"]["key_configured"]
        busy = Run("busy","cid")
        app.state.agent.runs["busy"] = busy
        assert client.put("/api/provider",json={"provider":"deepseek"}).status_code == 409
        busy.status = "completed"
        assert client.put("/api/provider",json={"provider":"invalid"}).status_code == 422
    with TestClient(create_app(tmp_path / "data")) as client:
        auth(client)
        restored = client.put("/api/provider",json={"provider":"deepseek"}).json()
        assert restored["model"] == "remembered-deepseek"
        assert restored["deepseek_thinking"] is True
        assert get_key(tmp_path / "data",Settings(**restored)) == "deepseek-secret"
        assert stat.S_IMODE((tmp_path / "provider-profiles.local.json").stat().st_mode) == 0o600
        client.put("/api/provider",json={"provider":"ollama"}).raise_for_status()
        assert client.get("/api/settings").json()["model"] == "qwen2.5:0.5b"


def test_key_edit_scope_does_not_follow_another_active_provider(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG", tmp_path / "config.json")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with TestClient(create_app(tmp_path / "data")) as client:
        auth(client)
        # The active provider stays Ollama while the settings form edits other profiles.
        for provider, url, key in [("openai_compatible","https://one.example/v1","one-secret"), ("deepseek","https://two.example/v1","two-secret")]:
            client.put("/api/model/key",json={"provider":provider,"base_url":url,"key":key}).raise_for_status()
        assert client.get("/api/settings").json()["provider"] == "ollama"
        client.request("DELETE","/api/model/key",json={"provider":"deepseek","base_url":"https://two.example/v1"}).raise_for_status()
        assert get_key(tmp_path / "data",Settings(provider="openai_compatible",external_base_url="https://one.example/v1")) == "one-secret"
        assert get_key(tmp_path / "data",Settings(provider="deepseek",external_base_url="https://two.example/v1")) == ""
        assert client.put("/api/model/key",json={"provider":"deepseek","base_url":"https://user:password@example.com","key":"do-not-store"}).status_code == 422
