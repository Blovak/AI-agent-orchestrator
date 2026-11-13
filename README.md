# AI Agent Orchestrator

Lokální AI agent s českým webovým rozhraním, připojením k MCP serverům a trvalým auditem komunikace. První verze pro jednoho uživatele, postavená na open source [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), [FastAPI](https://github.com/fastapi/fastapi) a [Ollama](https://github.com/ollama/ollama). Nepotřebuje cloudové API ani placený klíč.

## Spuštění

Vyžaduje Python 3.11+ a lokální Ollamu. Z kořene repozitáře:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.lock
./scripts/start.sh
```

Otevřete **http://127.0.0.1:8765**. Pokud Ollama neběží, spusťte `ollama serve` v dalším terminálu. Výchozí model `qwen2.5:0.5b` je malý a na cílovém počítači už nainstalovaný. Na jiném počítači jej nejprve stáhněte:

```bash
ollama pull qwen2.5:0.5b
```

Model změníte v Nastavení. Malý model je vhodný k ověření zapojení, ale může chybovat při výběru nástrojů. Pro náročnější úkoly zvolte silnější model s podporou tool calling podle dostupné RAM/VRAM. Aplikace modely sama nestahuje a neposílá požadavky na cloudový fallback.

## První vyzkoušení

1. V **MCP servery** otestujte „Lokální demo“. Uvidíte nástroje `add` a `local_time`.
2. V nové konverzaci napište: `Sečti 28 a 47 pomocí nástroje add.`
3. Pokud model požádá o nástroj, zkontrolujte argumenty a schvalte volání. Očekávaný výsledek je 75.
4. V komunikačním logu rozbalte `llm.request`, `mcp.sent` a `mcp.received`.
5. Tlačítkem **Export auditu** stáhnete JSONL zvolené konverzace.

Pokud model odpoví bez volání nástroje, bude to vidět v auditu. Samotná správná odpověď modelu není důkaz provedení nástroje.

## Co je implementované

- Chat a uložená historie konverzací, výběr lokálního modelu, systémové instrukce.
- MCP `stdio` a `streamable_http`, inicializace, stránkovaný seznam nástrojů a volání nástrojů.
- Vícekroková smyčka model → schválení → MCP nástroj → model.
- Schvalování každého nástroje, odmítnutí, timeout, zastavení běhu a limit kroků.
- Živý audit s filtrem a export JSONL; data přežívají restart aplikace.
- Přibalený MCP demo server, testy skutečného stdio spojení a testy orchestrace s řízenými odpověďmi modelu.
- UI bez CDN, externích fontů, analytiky a sestavovacího kroku.

## Konfigurace MCP

Výchozí nastavení je v `config.example.json`. UI při uložení vytvoří `config.local.json`, který Git ignoruje. Během aktivního běhu nastavení měnit nelze. Každý běh otevře čerstvé spojení a udrží je po dobu celého úkolu; mezi běhy se spojení uzavírá.

Příklad dalšího lokálního serveru:

```json
{
  "id": "my-server",
  "name": "Můj server",
  "transport": "stdio",
  "command": "/absolutni/cesta/k/programu",
  "args": ["--mcp"],
  "env": {"API_KEY": "MY_SERVER_API_KEY"},
  "enabled": true,
  "require_approval": true
}
```

`{python}` v poli `command` znamená Python právě běžící aplikace. Pracovní adresář stdio procesů je kořen projektu. Procesy nejsou sandboxované: používejte důvěryhodné servery. Schvalování chrání volání nástrojů; samotné spuštění nakonfigurovaného serveru při běhu nebo testu se znovu nepotvrzuje.

Příklad Streamable HTTP:

```json
{
  "id": "remote",
  "name": "HTTP MCP",
  "transport": "streamable_http",
  "url": "http://127.0.0.1:9000/mcp",
  "headers": {"Authorization": "MY_MCP_AUTHORIZATION"},
  "enabled": true,
  "require_approval": true
}
```

Hodnoty v `env` a `headers` jsou **názvy proměnných prostředí**, nikoli přímo tajné klíče. Například před spuštěním nastavte `MY_MCP_AUTHORIZATION` na celý řetězec `Bearer …`. Proměnné musí existovat v prostředí procesu aplikace. `.env` se automaticky nenačítá. Přímé API klíče nevkládejte do konfigurace ani do Gitu. OAuth přihlášení zatím není implementované.

## Audit a soukromí

Kanonické úložiště je **`data/orchestrator.sqlite3`** (SQLite WAL). Obsahuje:

- uživatelské zprávy a dokončené konverzační kroky;
- celé JSON požadavky na Ollamu včetně systémových instrukcí a odpovědi HTTP;
- MCP JSON-RPC zprávy v obou směrech včetně inicializace, notifikací, výsledků a chyb;
- stderr lokálního MCP procesu, zapsaný při uzavření připojení;
- žádosti a rozhodnutí o schválení, chyby a ukončení běhu;
- globální události startu, zastavení a změny nastavení.

Audit zaznamenává aplikační obsah; nejde o síťový packet capture. HTTP autentizační hlavičky, TCP/TLS rámce a interní komunikace uvnitř serverů se nezapisují. Export zahrnuje události vybrané konverzace, včetně MCP komunikace. Globální události jsou dostupné přímo v SQLite. Částečně dokončený běh zůstává v auditu a jeho neúplné nástrojové kroky se neposílají do dalšího kontextu modelu. Po restartu se rozpracované běhy automaticky neopakují.

Adresář `data` má oprávnění 0700 a databáze 0600. Log se automaticky nemaže ani nezkracuje: může obsahovat citlivé dokumenty a postupně růst. Není šifrovaný ani odolný proti změnám uživatelem počítače. Pro zálohu použijte SQLite backup API nebo aplikaci nejprve zastavte; nekopírujte samotný soubor živé WAL databáze.

Agent i inference běží lokálně. Pokud nakonfigurujete vzdálený MCP server, odešlou se mu argumenty nástrojů; jeho výsledky se pak předají lokálnímu modelu. Konverzace, logy, lokální konfigurace a virtuální prostředí jsou v `.gitignore` a na GitHub se neukládají.

## Provoz a omezení první verze

Server se váže na `127.0.0.1`, používá jeden worker a dovoluje jeden aktivní běh současně, aby menší počítač nepřetěžoval model. API chrání náhodný token pro dané spuštění, kontrola Host a Origin a CSP; token UI získá ze stránky načtené lokálně. Jde o aplikaci pro jednoho uživatele, nikoli službu s účty. Nevystavujte ji přes veřejný proxy server.

Při zrušení se neodesílají další nástroje, ale už provedenou externí akci nelze vzít zpět. Běžící inference v Ollamě může po přerušení HTTP požadavku krátce pokračovat. Záměrně neexistuje automatický retry nástrojů, který by mohl akci provést dvakrát.

Zatím nejsou připojené konkrétní osobní MCP servery ani cloudové služby. Resources, prompts, sampling, elicitation, starý SSE transport, OAuth, streamování tokenů a dlouhodobé plánování úloh nejsou součástí první verze. Nepodporované serverové požadavky odmítne MCP SDK. Nástroje jsou přístupné přes model; ruční test připojení pouze vypíše jejich nabídku.

Proměnné pro provoz: `ORCHESTRATOR_PORT` (výchozí 8765), `ORCHESTRATOR_DATA_DIR`, `ORCHESTRATOR_CONFIG`. Spouštějte z checkoutu a pro trvalý provoz ponechte startovací skript otevřený v terminálu nebo jej zapojte do svého správce procesů.

## Vývoj

```bash
.venv/bin/python -m pytest -q
node --check orchestrator/static/app.js
```

`requirements.lock` zachycuje ověřené verze runtime i testovacích závislostí. Pro práci s aktualizovanými verzemi lze místo locku použít `.venv/bin/pip install -e '.[test]'` a po otestování aktualizovat lock.

Návrh architektury a další možnosti rozšíření: [docs/architecture.md](docs/architecture.md).

Výsledky testů a praktická omezení: [docs/validation.md](docs/validation.md). Volitelné smoke testy běžící aplikace: `scripts/smoke_local.py` a `scripts/smoke_browser.py` (pro druhý nainstalujte `playwright`; používá `/usr/bin/google-chrome`).
