# Ověření první verze

Ověřeno 13. 11. 2026 na Linuxu, Python 3.12.3, Google Chrome a existující lokální Ollamě. Přesné Python závislosti jsou v `requirements.lock`.

## Automatické testy

`python -m pytest -q`: **9 passed**.

- Skutečný lokální MCP stdio proces: inicializace, výpis nástrojů, součet a obousměrný JSON-RPC audit.
- Skutečný MCP Streamable HTTP server na localhost: výpis nástrojů, součet a audit.
- Orchestrace se řízenou HTTP odpovědí modelu: schválení i odmítnutí nástroje, zrušení čekajícího volání, chyba modelu, zastavení na limitu kroků.
- Lokální API: token, kontrola Origin a Host, validace zpráv, uložení konfigurace, export a historie po opětovném vytvoření aplikace.

`pip check`: bez porušených závislostí. `node --check orchestrator/static/app.js`: bez chyb syntaxe.

Testy lokálních podprocesů a socketů vyžadovaly spuštění mimo omezený Codex sandbox. Závislost Starlette při testování upozorňuje na budoucí přechod testovacího klienta z httpx na httpx2; současné ověřené prostředí funguje.

## Skutečný model a prohlížeč

`scripts/smoke_local.py` prošel s lokálním modelem `qwen2.5:0.5b`: model navrhl nástroj `add`, schválené volání vrátilo 75 a audit obsahoval požadavek, výsledek a dokončení.

`scripts/smoke_browser.py` prošel v nainstalovaném Google Chrome:

- nová konverzace, test demo MCP serveru a čtení nastavení;
- odeslání zprávy skutečnému modelu, zobrazení argumentů a schválení nástroje v UI;
- odpověď s výsledkem 75 a stažení JSONL s událostí schválení a `tools/call`;
- desktop 1440 × 1000 a mobil 390 × 844 bez horizontálního přetečení;
- bez JavaScriptových výjimek.

Screenshoty a audit testovacích konverzací zůstávají lokálně v `data/screenshots/` a databázi, mimo Git. Playwright je volitelný vývojový nástroj a není runtime závislostí aplikace.

Malý model při jednom z mezikroků testování místo skutečného volání vygeneroval pouze text. Proto první verze používá čitelné aliasy nástrojů a teplotu 0; finální průchod s tímto nastavením prošel. Tento smoke test není zárukou spolehlivosti modelu pro jiné úlohy. Konkrétní uživatelovy MCP služby a OAuth nebyly ověřené ani připojené.
