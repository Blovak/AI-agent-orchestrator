# Návrh a rozhodnutí

## Tok požadavku

```mermaid
flowchart LR
  UI[České webové UI] --> API[Lokální FastAPI]
  API --> AG[Agentní smyčka]
  AG <--> AD[Adaptér modelu]
  AD <--> LL[Ollama na localhost]
  AD <--> EXT[Externí kompatibilní API]
  AG --> AP[Schválení uživatelem]
  AP --> MCP[Oficiální MCP Python SDK]
  MCP <--> STDIO[Lokální stdio servery]
  MCP <--> HTTP[Streamable HTTP servery]
  AG --> DB[(Lokální SQLite audit)]
  MCP --> DB
  DB --> UI
```

Model navrhne nástroj a argumenty, aplikace je zobrazí uživateli, teprve souhlas dovolí zavolat server. Výsledky včetně `isError` se vracejí modelu. Maximální počet kroků, timeout schválení, timeout MCP požadavku a možnost zrušení omezují délku běhu. MCP nástroje dostávají stabilní alias podle ID serveru a názvu nástroje, takže se shodné názvy z různých serverů nekříží.

## Proč menší vlastní nadstavba

Open WebUI a LibreChat jsou možné širší základy pro obecné chatovací pracoviště. Pro tento požadavek je prioritou audit na úrovni MCP JSON-RPC, lokální provoz bez cloudových účtů a snadné přizpůsobení. Proto první verze používá open source protokolové SDK a malou čitelnou agentní smyčku. Nelze ji zaměňovat za plnou náhradu všech funkcí velkých chatovacích systémů.

## Moduly

| Modul | Odpovědnost |
| --- | --- |
| `orchestrator/app.py` | Lokální API, ochrana přístupu, frontend, životní cyklus |
| `orchestrator/agent.py` | Model, registry nástrojů, schvalování, běhy |
| `orchestrator/models.py` | Adaptéry Ollama, DeepSeek a Chat Completions, historie nástrojů, privátní klíč |
| `orchestrator/mcp_client.py` | Transporty, tap obou směrů MCP, seznam nástrojů |
| `orchestrator/store.py` | SQLite historie, audit, JSONL export |
| `orchestrator/config.py` | Validace a ukládání nastavení |
| `orchestrator/static/` | České UI bez frontendových závislostí |
| `orchestrator/demo_server.py` | Reálný lokální MCP server pro ověření |

## Navazující rozvoj

1. Připojit vybrané uživatelovy MCP servery a na reálných úkolech vybrat model podle hardwaru.
2. Doplnit konkrétní politiky povolených nástrojů a oddělený sandbox pro stdio procesy.
3. Přidat resources/prompts, OAuth a volitelný další lokální inference backend.
4. Podle provozu doplnit šifrování, retenční pravidla, zálohování a hledání v auditu.
5. Doplnit streamování odpovědí, frontu úkolů a případně více pracovních agentů.

Jde o možné další kroky, ne o implementované funkce.

## Přepínání modelu a přehled komunikace

Uložená historie zachovává ID volání nástrojů. Adaptér překládá argumenty na JSON řetězce a výsledky na `tool_call_id` pro Chat Completions, nebo na objekty a `tool_name` pro Ollamu. Starší historie bez ID se při odesílání doplní deterministickými ID. Uložené konverzace se při přepnutí poskytovatele nemažou.

`static/audit.js` vytváří lidsky čitelný pohled nad původním auditem: čtyři směry mají vlastní barvy i textové popisky. MCP odpověď se páruje s posledním odpovídajícím požadavkem podle serveru, ID zprávy a směru. Inicializace, výpisy nástrojů a duplicitní interní události jsou ve výchozím pohledu skryté. Úplný audit a export se nemění; technické podrobnosti jsou rozbalitelné. Časová osa jde od prvního kroku k poslednímu.

DeepSeek má vlastní preset a ovládání Thinking režimu. `reasoning_content` se zachová v uložených zprávách a předává pouze DeepSeek adaptéru; generické Chat Completions ani Ollama tento poskytovatelský parametr nedostávají.

## Profily a uchování klíčů

Aktivní nastavení zůstává v `config.local.json`. Každé uložení si navíc pamatuje připojovací část profilu podle poskytovatele v `provider-profiles.local.json`. Přepnutí přes `/api/provider` obnoví tento profil a zachová globální nastavení. Klíče jsou oddělené v privátním `data/model-key.json` verze 2 podle dvojice poskytovatel + URL. Migrace starého jediného klíče probíhá před obsluhou požadavků. Uložení a smazání klíče podporuje explicitní cíl, aby úprava rozpracovaného profilu neměnila klíč jiného aktivního poskytovatele. API vrací jen stav dostupnosti klíče, nikdy jeho hodnotu.
