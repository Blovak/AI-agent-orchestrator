// Human readable projection of the immutable wire audit, including old conversations.
function auditText(value) {
  if (typeof value === 'string') return value;
  if (Array.isArray(value?.content)) return value.content.map(c => c.text || `[${c.type}]`).join('\n');
  return JSON.stringify(value, null, 2) ?? '';
}
function auditEntry(event, allEvents) {
  const p = event.payload, m = p.message || {}, server = p.server || 'server';
  const text = value => auditText(value).slice(0, 1600);
  const entry = (direction, title, body = '', tone = 'system', technical = false) => ({direction, title, body: text(body), tone, technical});
  if (event.kind === 'llm.request') {
    const last = p.messages?.at(-1);
    return entry('Agent → Model', `Požadavek na model ${p.model || ''}`, `${p.provider === 'deepseek' ? 'DeepSeek API' : p.provider === 'openai_compatible' ? 'Externí API' : 'Lokální Ollama'} · ${p.messages?.length || 0} zpráv v kontextu · ${p.tools?.length || 0} dostupných nástrojů\n${last?.role === 'tool' ? 'Předávám výsledek nástroje:\n' : 'Poslední zpráva:\n'}${text(last?.content || '')}`, 'agent-model');
  }
  if (event.kind === 'llm.response') {
    let data; try { data = typeof p.body === 'string' ? JSON.parse(p.body) : p.body; } catch { data = {}; }
    const response = data?.message || data?.choices?.[0]?.message || {};
    if (p.status >= 400) return entry('Model → Agent', `Chyba modelu (HTTP ${p.status})`, data?.error?.message || data?.error || p.body, 'error');
    const calls = response.tool_calls || [];
    const tools = calls.map(c => `${c.function.name.replace(/_[a-f0-9]{8}$/, '').replace('__', ' / ')}\n${text(c.function.arguments)}`).join('\n');
    return entry('Model → Agent', calls.length ? 'Model navrhuje použití nástroje' : 'Odpověď modelu', [response.content, tools].filter(Boolean).join('\n'), 'model');
  }
  if (event.kind === 'mcp.sent' || event.kind === 'mcp.received') {
    const sent = event.kind === 'mcp.sent';
    const direction = sent ? `Agent → MCP · ${server}` : `MCP · ${server} → Agent`;
    let request = m;
    if (!m.method && m.id !== undefined) {
      request = allEvents.findLast(e => e.id < event.id && e.payload.server === p.server &&
        e.kind === (sent ? 'mcp.received' : 'mcp.sent') && e.payload.message?.id === m.id && e.payload.message?.method)?.payload.message || {};
    }
    const method = request.method;
    const names = {'initialize':'Navázání spojení','notifications/initialized':'Spojení připraveno','tools/list':'Seznam dostupných nástrojů','tools/call':`Nástroj ${request.params?.name || ''}`};
    if (m.error) return entry(direction, 'MCP server vrátil chybu', m.error.message || m.error, 'error');
    if (method === 'tools/call') {
      return entry(direction, sent ? `Volám nástroj ${request.params?.name || ''}` : `Výsledek nástroje ${request.params?.name || ''}`,
        sent ? request.params?.arguments : m.result, sent ? 'agent-mcp' : (m.result?.isError ? 'error' : 'mcp'));
    }
    return entry(direction, names[method] || method || 'Protokolová zpráva', m.result?.tools ? m.result.tools.map(t => t.name).join(', ') : '', sent ? 'agent-mcp' : 'mcp', true);
  }
  const titles = {'conversation.created':'Konverzace vytvořena','run.started':'Agent zahájil úkol','run.finished':'Běh dokončen',
    'run.cancelled':'Běh zastaven','run.error':'Chyba při zpracování úkolu','approval.request':'Čeká se na vaše schválení',
    'approval.decision':p.allowed ? 'Volání jste schválili' : 'Volání jste odmítli','approval.timeout':'Čas na schválení vypršel',
    'mcp.connect':'Připojuji MCP server','mcp.disconnect':'MCP spojení uzavřeno','mcp.stderr':'Diagnostika MCP procesu','mcp.error':'Chyba MCP spojení'};
  return entry(event.kind.startsWith('approval.') ? 'Uživatel ↔ Agent' : 'Agent', titles[event.kind] || event.kind,
    p.error || (event.kind === 'run.finished' ? ({completed:'Úkol dokončen.',failed:'Úkol skončil chybou.',cancelled:'Úkol byl zastaven.'})[p.status] || p.status : '') || (p.tool ? `${p.server} / ${p.tool}` : ''),
    event.kind.includes('error') ? 'error' : 'system', !event.kind.startsWith('run.') && !event.kind.startsWith('approval.'));
}
