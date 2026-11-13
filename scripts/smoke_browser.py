"""Optional UI check: pip install playwright; uses the installed Google Chrome."""
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent.parent
out = root / "data" / "screenshots"
out.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 1000}, device_scale_factor=1)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto("http://127.0.0.1:8765")
    page.get_by_role("button", name="＋ Nová konverzace").click()
    page.get_by_text("Vaše kontrola.", exact=False).wait_for()
    page.screenshot(path=str(out / "desktop.png"), full_page=True)
    page.get_by_role("button", name="⌘ MCP servery").click()
    page.get_by_role("heading", name="Připojené MCP servery").wait_for()
    page.get_by_role("button", name="Otestovat připojení").click()
    page.locator("#server-result").wait_for(state="visible", timeout=20000)
    result = json.loads(page.locator("#server-result").inner_text())
    assert {t["name"] for t in result["tools"]} == {"add", "local_time"}
    page.get_by_role("button", name="⚙ Nastavení").click()
    page.get_by_role("heading", name="Vaše lokální prostředí").wait_for()
    assert page.locator("#model").input_value() == "qwen2.5:0.5b"
    assert json.loads(page.locator("#server-json").input_value())[0]["id"] == "demo"
    page.get_by_role("button", name="◌ Konverzace").click()
    page.locator("#prompt").fill("Sečti 28 a 47 pomocí nástroje add. Odpověz česky jednou větou.")
    page.get_by_role("button", name="Odeslat ↑").click()
    page.get_by_role("button", name="Schválit volání").wait_for(timeout=120000)
    assert "28" in page.locator(".approval pre").inner_text()
    page.get_by_role("button", name="Schválit volání").click()
    page.get_by_text("Dokončeno", exact=True).wait_for(timeout=120000)
    assert "75" in page.locator("#messages").inner_text()
    page.screenshot(path=str(out / "conversation.png"), full_page=True)
    with page.expect_download() as download:
        page.get_by_role("button", name="↓ Export auditu").click()
    download.value.save_as(str(out / "browser-audit.jsonl"))
    audit = [json.loads(line) for line in (out / "browser-audit.jsonl").read_text().splitlines()]
    assert any(e["kind"] == "approval.decision" and e["payload"]["allowed"] for e in audit)
    assert any(e["kind"] == "mcp.sent" and e["payload"]["message"].get("method") == "tools/call" for e in audit)
    page.set_viewport_size({"width": 390, "height": 844})
    page.screenshot(path=str(out / "mobile.png"), full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert page.locator("#send").is_visible()
    assert not errors, errors
    browser.close()
print("UI passed: chat, tool approval, real inference, audit download, MCP test, settings, mobile layout; no JavaScript errors")
print("Screenshots:", out)
