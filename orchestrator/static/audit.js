// Human readable projection of the immutable wire audit, including old conversations.
function auditText(value) {
  if (typeof value === 'string') return value;
  if (Array.isArray(value?.content)) return value.content.map(c => c.text || `[${c.type}]`).join('\n');
  return JSON.stringify(value, null, 2) ?? '';
}
function responseUsage(payload) {
  if (payload.usage) return payload.usage;
  let data; try { data = typeof payload.body === 'string' ? JSON.parse(payload.body) : payload.body; } catch { data = {}; }
  const source = data?.usage || data || {};
  const valid = value => Number.isInteger(value) && value >= 0 ? value : null;
  const incoming = valid(data?.usage ? source.prompt_tokens : source.prompt_eval_count);
  const outgoing = valid(data?.usage ? source.completion_tokens : source.eval_count);
  return {input_tokens: incoming, output_tokens: outgoing, total_tokens: valid(source.total_tokens) ?? (incoming !== null && outgoing !== null ? incoming + outgoing : null)};
}
function auditUsage(event, allEvents) {
  const unknown = {input_tokens:null,output_tokens:null,total_tokens:null};
  if (event.kind === 'llm.request') {
    const later = allEvents.filter(e => e.id > event.id);
    let response;
    if (event.payload.request_id) response = later.find(e => e.kind === 'llm.response' && e.payload.request_id === event.payload.request_id);
    else {
      for (const e of later) {
        if (e.kind === 'llm.response') { response = e; break; }
        if (['llm.request','run.started','run.finished'].includes(e.kind)) break;
      }
    }
    return {usage:response ? responseUsage(response.payload) : unknown, note:response ? 'Za celé volání modelu; stejné údaje jsou i u odpovědi. Pomlčka znamená, že údaj poskytovatel nevrátil.' : later.some(e => e.kind === 'run.finished') ? 'Požadavek nemá odpověď s údaji o spotřebě.' : 'Spotřeba zatím není známá. Zobrazí se, pokud ji model vrátí.'};
  }
  if (event.kind === 'llm.response') {
    const usage = responseUsage(event.payload);
    const missing = [usage.input_tokens,usage.output_tokens,usage.total_tokens].some(value => value == null);
    return {usage, note:missing ? 'Poskytovatel nevrátil všechny údaje o spotřebě; chybějící hodnoty jsou označené pomlčkou.' : 'Za celé volání modelu. Vstup zahrnuje předaný kontext; výstup i vykázané Thinking tokeny.'};
  }
  if (event.kind === 'run.finished') {
    let usage = event.payload.usage;
    if (!usage) {
      const start = allEvents.findLast(e => e.id < event.id && e.kind === 'run.started');
      if (!start) return {usage:unknown,note:'Součet tokenů pro tento starší běh není dostupný.'};
      const scope = allEvents.filter(e => e.id > start.id && e.id < event.id);
      const responses = scope.filter(e => e.kind === 'llm.response').map(e => responseUsage(e.payload));
      const requests = scope.filter(e => e.kind === 'llm.request').length;
      usage = {requests, complete:true};
      for (const key of ['input_tokens','output_tokens','total_tokens']) {
        const known = responses.map(u => u[key]).filter(value => value !== null);
        usage[key] = known.length ? known.reduce((a,b) => a+b,0) : requests ? null : 0;
        if (known.length !== requests) usage.complete = false;
      }
    }
    return {usage, note:`Součet za běh · ${usage.requests ?? '?'} volání modelu.${usage.complete ? '' : ' Neúplný součet: některé údaje poskytovatel nevrátil nebo byl běh přerušen.'}`};
  }
  return {usage:unknown, note:event.kind.startsWith('mcp.') ? 'MCP krok nemá samostatnou spotřebu LLM. Obsah předaný modelu se započítá do jeho vstupu.' : 'Tento krok nevolá model; nemá samostatnou spotřebu tokenů.'};
}
function auditEntry(event, allEvents) {
  const p = event.payload, m = p.message || {}, server = p.server || 'server';
  const text = value => auditText(value).slice(0, 1600);
  const entry = (direction, title, body = '', tone = 'system', technical = false) => ({direction, title, body: text(body), tone, technical});
  if (event.kind === 'llm.request') {
    const last = p.messages?.at(-1);
    const reasoning = p.reasoning_effort === 'none' ? '\nPřemýšlení vypnuto pro kompatibilitu nástrojů s Chat Completions.' : '';
    return entry('Agent → Model', `Požadavek na model ${p.model || ''}`, `${p.provider === 'deepseek' ? 'DeepSeek API' : p.provider === 'openai_compatible' ? 'Externí API' : 'Lokální Ollama'} · ${p.messages?.length || 0} zpráv v kontextu · ${p.tools?.length || 0} dostupných nástrojů${reasoning}\n${last?.role === 'tool' ? 'Předávám výsledek nástroje:\n' : 'Poslední zpráva:\n'}${text(last?.content || '')}`, 'agent-model');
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
