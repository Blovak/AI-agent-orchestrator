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

## Verze 0.2: externí model, formulář MCP a čitelný audit

`python -m pytest -q`: **14 passed**. Nové testy ověřují kompatibilní externí API, autentizační hlavičku, schválení před voláním, návaznost `tool_call_id`, převod historie mezi poskytovateli, doplnění ID starší historie, dva návrhy téhož nástroje, oprávnění a vazbu uloženého klíče na API URL a CRUD MCP serverů včetně blokování změn za běhu.

`node tests/test_audit.cjs`: prošlo. Ověřeny směry komunikace, výsledek MCP, odpověď Ollamy i Chat Completions, skrytí technických událostí a správné párování i při opakovaných JSON-RPC ID po novém připojení.

`scripts/smoke_extensions.py`: prošlo v Chromu. Izolovaná aplikace s dočasnou konfigurací a lokálním simulátorem externího API ověřila přes UI přidání, otestování, úpravu a odebrání MCP serveru; uložení externího připojení a klíče; schválení skutečného stdio nástroje; druhý požadavek na model s výsledkem; čtyři směry komunikace; přepínač technických událostí; mobilní rozložení a export bez testovacího klíče. Osobní konfigurace nebyla testem měněna.

Skutečný placený poskytovatel zatím nebyl ověřen: uživatel nevybral službu ani neposkytl API klíč. Ověřený je protokol a celý průchod proti simulátoru; kompatibilita konkrétní služby závisí na jejích podporovaných modelech a parametrech.


## DeepSeek

Backendové testy byly rozšířené o DeepSeek s vypnutým i zapnutým Thinking režimem: kontrolují hlavičku, formát požadavku, schválení, výsledek nástroje a zachování `reasoning_content` při dalším požadavku i po uložení historie. Celkem **16 Python testů** a testy čitelného auditu v Node.

Prohlížečový test nyní navíc vybírá DeepSeek, kontroluje předvyplněnou adresu, model a proměnnou klíče a ověřuje Thinking stav při nástrojovém cyklu proti lokálnímu simulátoru. Autentizace skutečného DeepSeek účtu a placené volání vyžadují uživatelův klíč a nebyly provedeny.

## Spotřeba tokenů

**25 Python testů prošlo**. Přibylo ověření normalizace Ollama a kompatibilního API, skutečných nul, chybějících a neplatných hodnot, dopočtu celku, nezdvojení cache/reasoning tokenů a neúplných součtů. Integrační testy externích modelů kontrolují korelaci požadavku s odpovědí a součet dvou volání bez dvojího započtení.

Node testy prošly včetně doplnění metrik ze starších logů, párování požadavku a odpovědi, součtu běhu, chybějící odpovědi a hranice mezi dvěma běhy. Prohlížečový test proti simulátoru ověřil metriky volání (100 vstup, 20 výstup, 120 celkem), součet dvou volání (200 / 40 / 240), pomlčky u MCP a mobilní rozložení.

## Oprava GPT-6 Luna a výběr modelu v záhlaví

Původní lokální audit obsahoval HTTP 400: model odmítl function tools s výchozím reasoning effort přes `/chat/completions`. Oprava doplňuje `reasoning_effort: none` pro GPT-6 Luna / Sol s nástroji. Ověřeno proti skutečnému nakonfigurovanému GPT-6 Luna: oba požadavky vrátily HTTP 200, skutečný demo nástroj provedl součet a finální odpověď obsahovala 75. Audit ověření je v lokální historii, konverzace `2a849797497c4329b6472bc4f3d7e172`.

**30 Python testů prošlo**: včetně opravy vícekrokového nástrojového cyklu GPT-6, zachování defaultu bez nástrojů, původní chyby poskytovatele bez vyzrazení klíče a změny modelu bez změny poskytovatele, klíče či serverů. Kontrolováno odmítnutí přepnutí za běhu. Node testy auditu prošly.

Prohlížečový test vybírá alternativní model přímo v záhlaví, po obnovení stránky kontroluje jeho zachování a ověřuje, že oba požadavky skutečně použily nový model. Kontroluje také zablokování přepínače při čekání na schválení a rozložení na mobilu.

## Profily poskytovatelů a samostatné klíče

**34 Python testů prošlo**. Přibyly testy uchování několika klíčů podle poskytovatele a URL, bezpečného převodu původního jediného klíče, samostatného smazání, obnovy modelu, URL a Thinking po přepnutí i restartu a zachování globálních instrukcí a MCP serverů. Test explicitního cílení klíče ověřuje, že rozpracovaný profil nemůže přepsat či smazat klíč jiného aktivního poskytovatele. API profilů nevrací tajné hodnoty; soubory klíčů a profilů mají oprávnění 0600.

Prohlížečový test prošel s novými přepínači poskytovatele a modelu v záhlaví. Pro dva poskytovatele na stejné testovací URL uložil rozdílné klíče a kontroloval, že po přepnutí odešla správná autorizační hlavička. Po obnovení stránky zůstaly volby zachované; smazání druhého klíče neovlivnilo první. Kontrolováno zablokování obou přepínačů při schvalování i mobilní rozložení. Test používal lokální simulátor a dočasná data, nikoli placené API.
