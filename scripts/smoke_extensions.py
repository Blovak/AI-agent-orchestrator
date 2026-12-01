"""Isolated browser integration: external API simulator, MCP CRUD, readable audit."""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parent.parent
requests = []
discovery_keys = []


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data, status=200):
        raw = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        discovery_keys.append(self.headers.get("Authorization"))
        self.reply({"data": [{"id": "external-ui-test"}, {"id":"external-ui-alternative"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers.get("Authorization") != "Bearer ui-test-key":
            self.reply({"error": {"message": "Missing test key"}}, 401)
            return
        requests.append(body)
        assert body["thinking"] == {"type": "enabled"}
        if body["messages"][-1]["role"] == "tool":
            assert body["messages"][-1]["tool_call_id"] == "ui-call-1"
            assert body["messages"][-2]["reasoning_content"] == "synthetic-deepseek-state"
            message = {"role": "assistant", "content": "Výsledek je 75.\n" + "Dlouhý výstup pro ověření posouvání konverzace.\n" * 180}
        else:
            tool = next(t for t in body["tools"] if "/ add]" in t["function"]["description"])
            message = {"role": "assistant", "content": None, "tool_calls": [{"id": "ui-call-1", "type": "function", "function": {"name": tool["function"]["name"], "arguments": '{"a":28,"b":47}'}}]}
        message["reasoning_content"] = "synthetic-deepseek-state"
        self.reply({"choices": [{"message": message}], "usage": {"prompt_tokens":100,"completion_tokens":20,"total_tokens":120}})


with tempfile.TemporaryDirectory(prefix="orchestrator-ui-") as directory:
    tmp = Path(directory)
    provider = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    threading.Thread(target=provider.serve_forever, daemon=True).start()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = os.environ | {"ORCHESTRATOR_DATA_DIR": str(tmp / "data"), "ORCHESTRATOR_CONFIG": str(tmp / "config.json")}
    env.pop("ORCHESTRATOR_UI_TEST_KEY_UNUSED", None)
    process = subprocess.Popen([sys.executable, "-m", "uvicorn", "orchestrator.app:app", "--host", "127.0.0.1", "--port", str(port), "--no-access-log"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        base = f"http://127.0.0.1:{port}"
        with httpx.Client(trust_env=False, timeout=.5) as client:
            for _ in range(100):
                try:
                    client.get(base).raise_for_status()
                    break
                except httpx.TransportError:
                    assert process.poll() is None
                    time.sleep(.05)
            else:
                raise AssertionError("App did not start")
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(base)
            page.get_by_role("button", name="⌘ MCP servery").click()
            page.get_by_role("button", name="＋ Přidat MCP server").click()
            page.locator("#server-id").fill("extra")
            page.locator("#server-name").fill("Druhý demo server")
            page.locator("#server-command").fill("{python}")
            page.locator("#server-args").fill("-m\norchestrator.demo_server")
            page.locator("#server-enabled").uncheck()
            page.get_by_role("button", name="Uložit server", exact=True).click()
            card = page.locator(".server-card").filter(has=page.get_by_role("heading", name="Druhý demo server"))
            card.wait_for()
            card.get_by_role("button", name="Otestovat připojení").click()
            page.locator("#server-test-result").wait_for(state="visible")
            assert "add" in page.locator("#server-test-result").inner_text()
            card.get_by_role("button", name="Upravit", exact=True).click()
            page.locator("#server-name").fill("Upravený server")
            page.get_by_role("button", name="Uložit server", exact=True).click()
            page.get_by_role("heading", name="Upravený server").wait_for()
            page.locator(".server-card").filter(has=page.get_by_role("heading", name="Upravený server")).get_by_role("button", name="Odebrat", exact=True).click()
            page.get_by_role("heading", name="Upravený server").wait_for(state="hidden")
            page.get_by_role("button", name="⚙ Nastavení").click()
            page.locator("#provider").select_option("openai_compatible")
            page.locator("#provider").select_option("deepseek")
            assert page.locator("#external-base-url").input_value() == "https://api.deepseek.com"
            assert page.locator("#model").input_value() == "deepseek-flash"
            assert page.locator("#external-key-env").input_value() == "DEEPSEEK_API_KEY"
            page.locator("#deepseek-thinking").check()
            page.locator("#external-base-url").fill(f"http://127.0.0.1:{provider.server_port}/v1")
            page.locator("#external-key-env").fill("ORCHESTRATOR_UI_TEST_KEY_UNUSED")
            page.locator("#external-key").fill("ui-test-key")
            page.locator("#model").fill("external-ui-test")
            page.get_by_role("button", name="Uložit nastavení", exact=True).click()
            page.get_by_text("Nastavení uloženo.", exact=True).wait_for()
            assert page.locator("#external-key").input_value() == ""
            page.get_by_role("button", name="Ověřit připojení", exact=True).click()
            page.get_by_text("Připojení funguje.", exact=False).wait_for()
            page.locator("#quick-model").select_option("external-ui-alternative")
            page.get_by_text("Vybraný model: external-ui-alternative.",exact=False).wait_for()
            page.reload()
            expect(page.locator("#quick-model")).to_have_value("external-ui-alternative")
            page.get_by_role("button", name="＋ Nová konverzace").click()
            page.locator("#prompt").fill("Sečti 28 a 47.")
            page.get_by_role("button", name="Odeslat ↑").click()
            page.get_by_role("button", name="Schválit volání").wait_for(timeout=20000)
            assert page.locator("#quick-model").is_disabled()
            assert page.locator("#quick-provider").is_disabled()
            page.get_by_role("button", name="Schválit volání").click()
            page.get_by_text("Dokončeno", exact=True).wait_for(timeout=20000)
            assert len(requests) == 2
            assert all(request["model"] == "external-ui-alternative" for request in requests)
            for direction in ["Agent → Model", "Model → Agent", "Agent → MCP · demo", "MCP · demo → Agent"]:
                assert page.locator(".direction").filter(has_text=direction).count() > 0, direction
            assert "Výsledek nástroje add" in page.locator("#events").inner_text()
            assert "75" in page.locator(".tone-mcp .audit-body").inner_text()
            model_usage = page.locator(".tone-model .token-stats").first
            assert model_usage.inner_text().split() == ["Celkem","120","Vstup","100","Výstup","20"]
            assert page.locator(".tone-mcp .token-stats").first.inner_text().split() == ["Celkem","—","Vstup","—","Výstup","—"]
            total_card = page.locator(".audit-card").filter(has=page.get_by_role("heading",name="Běh dokončen",exact=True))
            assert total_card.locator(".token-stats").inner_text().split() == ["Celkem","240","Vstup","200","Výstup","40"]
            query_stats = page.locator(".message.assistant").last.locator(".message-metrics").last
            assert "240" in query_stats.inner_text()
            assert "200" in query_stats.inner_text()
            assert "Cena: nedostupná" in query_stats.inner_text()  # custom simulator has no official rates
            page.reload()
            expect(page.locator(".message.assistant").last.locator(".message-metrics").last).to_contain_text("240")
            for width, height in [(1440,1000),(1024,768),(800,700),(390,844),(390,600)]:
                page.set_viewport_size({"width":width,"height":height})
                for target in ["#composer", "#send"]:
                    rect = page.locator(target).bounding_box()
                    assert rect["y"] >= 0 and rect["y"] + rect["height"] <= height, (width,height,target,rect)
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                assert page.locator("#messages").evaluate("e => e.scrollHeight > e.clientHeight")
                page.locator("#messages").evaluate("e => e.scrollTop = e.scrollHeight")
            page.set_viewport_size({"width":1440,"height":1000})
            assert "Navázání spojení" not in page.locator("#events").inner_text()
            page.locator("#show-technical").check()
            assert "Navázání spojení" in page.locator("#events").inner_text()
            page.locator("#show-technical").uncheck()
            # Save a second provider at the same URL: keys must remain separate.
            page.get_by_role("button", name="⚙ Nastavení").click()
            page.locator("#provider").select_option("openai_compatible")
            page.locator("#external-base-url").fill(f"http://127.0.0.1:{provider.server_port}/v1")
            page.locator("#external-key-env").fill("ORCHESTRATOR_UI_TEST_SECOND_KEY_UNUSED")
            page.locator("#external-key").fill("second-ui-key")
            page.locator("#model").fill("external-ui-test")
            page.get_by_role("button", name="Uložit nastavení", exact=True).click()
            page.get_by_text("Nastavení uloženo.", exact=True).wait_for()
            expect(page.locator("#quick-provider")).to_have_value("openai_compatible")
            page.locator("#quick-provider").select_option("deepseek")
            page.get_by_text("Poskytovatel přepnut.",exact=False).wait_for()
            expect(page.locator("#quick-model")).to_have_value("external-ui-alternative")
            assert discovery_keys[-1] == "Bearer ui-test-key"
            page.locator("#quick-provider").select_option("openai_compatible")
            page.get_by_text("Obnoven model external-ui-test",exact=False).wait_for()
            assert discovery_keys[-1] == "Bearer second-ui-key"
            page.reload()
            expect(page.locator("#quick-provider")).to_have_value("openai_compatible")
            expect(page.locator("#quick-model")).to_have_value("external-ui-test")
            page.get_by_role("button", name="⚙ Nastavení").click()
            page.get_by_role("button", name="Smazat klíč tohoto připojení").click()
            page.get_by_text("Klíč tohoto připojení byl smazán.",exact=False).wait_for()
            page.locator("#quick-provider").select_option("deepseek")
            page.get_by_text("Obnoven model external-ui-alternative",exact=False).wait_for()
            assert discovery_keys[-1] == "Bearer ui-test-key"
            page.get_by_role("button", name="◌ Konverzace").click()
            out = ROOT / "data" / "screenshots"
            out.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(out / "extensions-desktop.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            page.screenshot(path=str(out / "extensions-mobile.png"), full_page=True)
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            with page.expect_download() as download:
                page.get_by_role("button", name="↓ Export auditu").click()
            download.value.save_as(str(tmp / "export.jsonl"))
            assert "ui-test-key" not in (tmp / "export.jsonl").read_text()
            assert "second-ui-key" not in (tmp / "export.jsonl").read_text()
            assert not errors, errors
            browser.close()
        print("Passed: browser MCP add/edit/test/delete, DeepSeek presets and key, Thinking state with tools, approval, both model turns, readable directions, technical toggle, mobile layout, export without key")
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        provider.shutdown()
        provider.server_close()
