# Návrh a rozhodnutí

## Tok požadavku

```mermaid
flowchart LR
  UI[České webové UI] --> API[Lokální FastAPI]
  API --> AG[Agentní smyčka]
  AG <--> LL[Ollama na localhost]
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

Jde o možné další kroky, ne o funkce obsažené v první verzi.
