# AI Agent Orchestrator

Lokální AI agent s českým webovým rozhraním, připojením k MCP serverům a trvalým auditem komunikace. Aplikace pro jednoho uživatele, postavená na open source [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk), [FastAPI](https://github.com/fastapi/fastapi) a [Ollama](https://github.com/ollama/ollama). Podporuje lokální Ollamu i volitelné externí API kompatibilní s OpenAI Chat Completions.

## Spuštění

Vyžaduje Python 3.11+ a buď lokální Ollamu, nebo externí modelové API. Z kořene repozitáře:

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
4. V časové ose sledujte barevně odlišené směry **Agent → Model**, **Model → Agent**, **Agent → MCP** a **MCP → Agent**. Protokolové JSON zprávy jsou v technických podrobnostech.
5. Tlačítkem **Export auditu** stáhnete JSONL zvolené konverzace.

Pokud model odpoví bez volání nástroje, bude to vidět v auditu. Samotná správná odpověď modelu není důkaz provedení nástroje.

## Co je implementované

- Chat a uložená historie konverzací, výběr lokálního nebo externího modelu, systémové instrukce.
- Formulář pro přidání, úpravu, zapnutí, vypnutí, otestování a odebrání MCP serverů.
- MCP `stdio` a `streamable_http`, inicializace, stránkovaný seznam nástrojů a volání nástrojů.
- Vícekroková smyčka model → schválení → MCP nástroj → model.
- Schvalování každého nástroje, odmítnutí, timeout, zastavení běhu a limit kroků.
- Čitelná časová osa s odesílatelem, příjemcem, názvem nástroje, argumenty a výsledkem; technické události lze zapnout samostatně.
- Živý audit s filtrem a export JSONL; data přežívají restart aplikace.
- Přibalený MCP demo server, testy skutečného stdio spojení a testy orchestrace s řízenými odpověďmi modelu.
- UI bez CDN, externích fontů, analytiky a sestavovacího kroku.

## Externí model

**V pravém horním rohu** lze přepínat poskytovatele (Ollama, OpenAI / jiné kompatibilní API, DeepSeek) i konkrétní model. Při změně poskytovatele se obnoví jeho poslední model, URL, název proměnné s klíčem a volba Thinking. Globální instrukce, MCP servery a konverzace zůstanou zachované. Nastavení připojení se pamatuje i po restartu.

Konkrétní model lze přepnout samostatně. Nabídka vychází ze seznamu aktuálně nastaveného poskytovatele a vždy obsahuje i uložený model. Změna se ihned uloží pro další zprávy; provider, URL, klíč, MCP servery a historie zůstanou stejné. Při aktivním běhu je přepínání zablokované i na API. Pokud poskytovatel seznam neposkytuje, vlastní ID lze dál zadat v Nastavení. Nabídka modelů sama o sobě nezaručuje jejich podporu Chat Completions a nástrojů.

V **Nastavení → Poskytovatel modelu → Externí API** vyplňte:

- základní URL, například `https://api.openai.com/v1` (aplikace připojí `/chat/completions`);
- přesné ID modelu podporovaného poskytovatelem;
- API klíč v chráněném vstupním poli, nebo název proměnné prostředí obsahující klíč.

Klikněte na **Uložit nastavení** a **Ověřit připojení**. Ověření načítá `/models`; některé kompatibilní služby tuto operaci nepodporují, i když chat funguje. Aplikace nevybírá automaticky náhradní model a nepřepíná sama mezi lokálním a externím API. Poskytovatel a model jsou viditelné v záhlaví i auditu. API volání mohou být zpoplatněná podle poskytovatele.

Implementace používá [formát OpenAI Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create). Pro práci s MCP potřebuje model podporovat `tools` / function calling. Nativní Anthropic Messages ani jiné nekompatibilní protokoly nejsou připojené; lze použít kompatibilní gateway. Pro běžný chat se bez MCP nástrojů pole `tools` neposílá.

Pro `gpt-6-luna` a `gpt-6-sol` (včetně datovaných snapshotů) aplikace při použití nástrojů přidává `reasoning_effort: "none"`: tuto kombinaci přes Chat Completions vyžaduje [oficiální dokumentace GPT-6](https://developers.openai.com/api/docs/guides/latest-model). Bez této volby vracelo API u GPT-6 Luna HTTP 400. Volba se u těchto modelů používá pouze s nástroji; další modely ani DeepSeek nemění. Pro přemýšlení současně s nástroji je potřeba budoucí adaptér Responses API. Původní chybová zpráva poskytovatele se nyní zachovává také v události chyby běhu.

Klíče z formuláře jsou uložené v `data/model-key.json` s oprávněními 0600, odděleně podle poskytovatele **a přesné adresy API**. Uložení nového klíče nepřepisuje ostatní připojení. Při návratu na dřívější adresu se použije její uložený klíč. Hodnota se nevrací do UI, nastavení, Gitu ani autorizačních záznamů v auditu. Při vyplnění formuláře prázdné pole ponechá stávající klíč. Tlačítko smazání odstraní pouze klíč poskytovatele a adresy zobrazených ve formuláři, ostatní klíče zachová. Klíč z prostředí má přednost a jeho smazání v UI prostředí nemění. Úložiště klíče není šifrované; ochranu zajišťují oprávnění souboru a zabezpečení počítače. Externí URL musí používat HTTPS, s výjimkou HTTP na localhost pro vlastní lokální kompatibilní server.

Profily připojení jsou v `provider-profiles.local.json` vedle lokální konfigurace; soubor neobsahuje klíče, má oprávnění 0600 a Git jej ignoruje. Starší soubor s jediným klíčem se při startu automaticky převede do nového úložiště bez ztráty existující hodnoty. Klíče přepsané už dřívější verzí aplikace v úložišti nejsou a je potřeba je zadat jednou znovu. Prázdné pole při uložení zachová již uložený klíč daného připojení.

## DeepSeek

V **Nastavení → Poskytovatel modelu → DeepSeek API** se obnoví uložený profil. Při prvním použití se předvyplní:

- URL `https://api.deepseek.com`;
- model `deepseek-flash`, s nabídkou `deepseek-v4-pro` a možností zadat vlastní ID;
- proměnná `DEEPSEEK_API_KEY`, případně lze klíč vložit přímo do chráněného pole.

Nastavení vychází z [oficiálního rychlého startu DeepSeek](https://api-docs.deepseek.com/). Uložte nastavení a ověřte připojení. API klíč získáte ve svém účtu DeepSeek; aplikace jej neobsahuje. Agent i logování dál běží lokálně, požadavky na model se posílají do DeepSeek.

Volba **DeepSeek: zapnout režim přemýšlení (Thinking)** umožní tento režim použít i s nástroji MCP. Ve výchozím stavu je vypnutá. Adaptér zachovává `reasoning_content` a předává ho v navazujících požadavcích, jak vyžaduje [DeepSeek Thinking Mode](https://api-docs.deepseek.com/guides/thinking_mode/). Stav se uchovává i mezi dokončenými zprávami; do běžného chatu se zobrazuje výsledná odpověď, plná komunikace je v technickém auditu.

## Konfigurace MCP

Výchozí nastavení je v `config.example.json`. UI při uložení vytvoří `config.local.json`, který Git ignoruje. Během aktivního běhu nastavení měnit nelze. Každý běh otevře čerstvé spojení a udrží je po dobu celého úkolu; mezi běhy se spojení uzavírá.

V **MCP servery → Přidat MCP server** zadejte ID, název a připojení. U stdio napište příkaz a každý argument na samostatný řádek. U HTTP zadejte URL. Volba schvalování je výchozí zapnutá. Uložený server můžete otestovat; výsledek testu ukáže nástroje i odkaz na komunikaci. Stejné nastavení lze zapsat do lokální konfigurace, například:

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

Pole pro zprávu zůstává v dostupné výšce okna. Posouvá se obsah konverzace a samostatně komunikační log; na úzkých obrazovkách je log pod konverzací. Dlouhé odpovědi, rozbalené technické detaily ani schvalování nevytlačí vstup mimo obrazovku.

Pod každou novou odpovědí modelu jsou vstupní, výstupní a celkové tokeny konkrétního volání. Poslední odpověď navíc obsahuje součet **celého dotazu**, včetně všech volání modelu při použití MCP nástrojů. Statistiky se ukládají spolu se zprávou, přežijí restart a nevstupují do kontextu modelu. U starších zpráv jsou původní údaje dál dostupné v komunikačním logu.

Cena je **odhad v USD**, nikoli fakturovaná částka. Lokální ceník v `orchestrator/pricing.py`, ověřený 14. 11. 2026, pokrývá přímé OpenAI API (GPT-6 Luna, GPT-6 Sol, GPT-6.1 Sol/Terra, GPT-6 Astra; standardní krátký kontext) a přímé DeepSeek API (Flash a V4 Pro). Zdroje: [OpenAI](https://developers.openai.com/api/docs/pricing), [GPT-6 Sol](https://developers.openai.com/api/docs/models/gpt-6-sol), [DeepSeek](https://api-docs.deepseek.com/quick_start/pricing). Započítává slevu vykázaných cache tokenů. DeepSeek ukazuje rozpětí mimo špičku–špička; chybějící počty cache tokenů rozšiřují rozpětí o možnou slevu. Lokální Ollama má nulový poplatek API, bez nákladů na hardware a elektřinu. U neznámého modelu, jiné gateway, dlouhého kontextu, jiné úrovně zpracování nebo neúplné spotřeby se cena označí jako nedostupná. Součet dotazu vyžaduje cenu každého volání. Odhady nezahrnují daně, individuální slevy, poplatky externích MCP služeb ani případné samostatně účtované zápisy cache. Ceník se neaktualizuje automaticky; použitá sazba a datum se uchovají v auditu, aby novější ceník nezměnil historii.

U každého kroku časové osy jsou **Celkem / Vstup / Výstup**. U požadavku i odpovědi modelu se ukazuje stejná spotřeba celého volání, jakmile ji poskytovatel vrátí. Karta dokončení běhu obsahuje součet všech jeho volání, každé započítané právě jednou. Vstup zahrnuje celý předaný kontext, nikoli pouze poslední zprávu. Výstup zahrnuje i Thinking tokeny, pokud je poskytovatel započítává do výstupní metriky; cache ani reasoning se nepřičítají podruhé.

Ollama používá `prompt_eval_count` / `eval_count`; DeepSeek a kompatibilní API používají `usage.prompt_tokens` / `completion_tokens` / `total_tokens`. Pokud celkový počet chybí, ale známe vstup i výstup, aplikace je sečte. Chybějící údaje jsou **—**, ne nula. Součet s chybějícími údaji nebo nedokončeným požadavkem je označený jako neúplný. MCP a schvalovací kroky nemají samostatnou měřenou spotřebu LLM; obsah MCP zahrnutý do požadavku se započítá do vstupu modelu.

Normalizované počty a součet běhu se ukládají také do JSONL auditu. Starší logy je umí zobrazit z původně uložených odpovědí, pokud obsahují měřené údaje. Nejde o odhad tokenizérem ani o výpočet ceny.

Kanonické úložiště je **`data/orchestrator.sqlite3`** (SQLite WAL). Obsahuje:

- uživatelské zprávy a dokončené konverzační kroky;
- celé JSON požadavky na zvolený model včetně systémových instrukcí a odpovědi HTTP;
- MCP JSON-RPC zprávy v obou směrech včetně inicializace, notifikací, výsledků a chyb;
- stderr lokálního MCP procesu, zapsaný při uzavření připojení;
- žádosti a rozhodnutí o schválení, chyby a ukončení běhu;
- globální události startu, zastavení a změny nastavení.

Audit zaznamenává aplikační obsah; nejde o síťový packet capture. HTTP autentizační hlavičky, TCP/TLS rámce a interní komunikace uvnitř serverů se nezapisují. Export zahrnuje události vybrané konverzace, včetně MCP komunikace. Globální události jsou dostupné přímo v SQLite. Částečně dokončený běh zůstává v auditu a jeho neúplné nástrojové kroky se neposílají do dalšího kontextu modelu. Po restartu se rozpracované běhy automaticky neopakují.

Adresář `data` má oprávnění 0700 a databáze 0600. Log se automaticky nemaže ani nezkracuje: může obsahovat citlivé dokumenty a postupně růst. Není šifrovaný ani odolný proti změnám uživatelem počítače. Pro zálohu použijte SQLite backup API nebo aplikaci nejprve zastavte; nekopírujte samotný soubor živé WAL databáze.

Agent a audit běží lokálně. Inference běží buď v Ollamě, nebo u vámi vybraného externího poskytovatele. Při externím modelu se mu předává historie vybrané konverzace, systémové instrukce, definice nástrojů a výsledky nástrojů. Při změně poskytovatele lze pokračovat ve starší konverzaci; pokud nechcete předat její historii novému poskytovateli, vytvořte novou. Pokud nakonfigurujete vzdálený MCP server, odešlou se mu argumenty jeho nástrojů. Konverzace, logy, lokální konfigurace a virtuální prostředí jsou v `.gitignore` a na GitHub se neukládají.

## Provoz a omezení

V Nastavení lze zadat libovolný kladný celý **maximální počet kroků** (například 100, 500 nebo 1000). Původní horní limit 40 byl odstraněn. Běh se dál zastaví po dosažení zadaného počtu; výchozí hodnota je 12.

Server se váže na `127.0.0.1`, používá jeden worker a dovoluje jeden aktivní běh současně, aby menší počítač nepřetěžoval model. API chrání náhodný token pro dané spuštění, kontrola Host a Origin a CSP; token UI získá ze stránky načtené lokálně. Jde o aplikaci pro jednoho uživatele, nikoli službu s účty. Nevystavujte ji přes veřejný proxy server.

Při zrušení se neodesílají další nástroje, ale už provedenou externí akci nelze vzít zpět. Běžící inference v Ollamě může po přerušení HTTP požadavku krátce pokračovat. Záměrně neexistuje automatický retry nástrojů, který by mohl akci provést dvakrát.

Zatím nejsou připojené konkrétní osobní MCP servery ani cloudové služby. Resources, prompts, sampling, elicitation, starý SSE transport, OAuth, streamování tokenů a dlouhodobé plánování úloh nejsou implementované. Nepodporované serverové požadavky odmítne MCP SDK. Nástroje jsou přístupné přes model; ruční test připojení pouze vypíše jejich nabídku.

Proměnné pro provoz: `ORCHESTRATOR_PORT` (výchozí 8765), `ORCHESTRATOR_DATA_DIR`, `ORCHESTRATOR_CONFIG`. Spouštějte z checkoutu a pro trvalý provoz ponechte startovací skript otevřený v terminálu nebo jej zapojte do svého správce procesů.

## Vývoj

```bash
.venv/bin/python -m pytest -q
node --check orchestrator/static/app.js
node tests/test_audit.cjs
```

`requirements.lock` zachycuje ověřené verze runtime i testovacích závislostí. Pro práci s aktualizovanými verzemi lze místo locku použít `.venv/bin/pip install -e '.[test]'` a po otestování aktualizovat lock.

Návrh architektury a další možnosti rozšíření: [docs/architecture.md](docs/architecture.md).

Výsledky testů a praktická omezení: [docs/validation.md](docs/validation.md). Volitelné smoke testy běžící aplikace: `scripts/smoke_local.py` a `scripts/smoke_browser.py` (pro druhý nainstalujte `playwright`; používá `/usr/bin/google-chrome`).

Izolované ověření externího API, formuláře MCP a přehledného auditu: `.venv/bin/python scripts/smoke_extensions.py`. Používá lokální simulátor poskytovatele, dočasnou konfiguraci a testovací klíč; neprovádí placené API volání.
