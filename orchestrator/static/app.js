const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="orchestrator-token"]').content;
let settingsCache = null, editingServer = null;
let agentBusy = false, modelSwitchPending = false, selectedModel = '';
let cid = null, currentRun = null, events = [], after = 0, polling = false, version = 0, messageSignature = '', approvalSignature = '';

async function api(path, options = {}) {
  const response = await fetch('/api' + path, {...options, headers: {'Content-Type': 'application/json', 'X-Orchestrator-Token': token, ...options.headers}});
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail || response.statusText));
  }
  return response.json();
}
function notice(text = '') { $('notice').textContent = text; $('notice').hidden = !text; }
function element(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
async function history() {
  const items = await api('/conversations');
  $('history').replaceChildren(...items.map(item => { const b = element('button', item.id === cid ? 'selected' : '', item.title); b.onclick = () => select(item.id); return b; }));
}
async function select(id) {
  cid = id; version++; after = 0; events = []; currentRun = null; messageSignature = ''; approvalSignature = '';
  $('messages').replaceChildren(); $('approvals').replaceChildren(); $('events').replaceChildren();
  localStorage.setItem('orchestrator-conversation', id); view('chat'); await history(); await poll();
}
async function newChat() { const result = await api('/conversations', {method: 'POST'}); await select(result.id); }
function welcome() {
  const box = element('div', 'welcome');
  box.append(element('div', 'welcome-icon', '◈'), element('h2', '', 'Váš agent. Vaše nástroje.\nVaše kontrola.'), element('p', '', 'Propojte lokální AI se svými MCP servery. Zadejte úkol a sledujte každý krok od požadavku až po výsledek.'));
  const b = element('button', 'suggestion', '↗ Vyzkoušet MCP\nSečti 28 a 47 pomocí nástroje add.');
  b.onclick = () => { $('prompt').value = 'Sečti 28 a 47 pomocí nástroje add.'; $('prompt').focus(); };
  box.append(b); $('messages').append(box);
}
function renderMessages(messages) {
  const sig = JSON.stringify(messages); if (sig === messageSignature) return; messageSignature = sig;
  const nearBottom = $('messages').scrollHeight - $('messages').scrollTop - $('messages').clientHeight < 100;
  $('messages').replaceChildren();
  if (!messages.length) welcome();
  for (const m of messages) {
    const box = element('div', 'message ' + m.role);
    const label = m.role === 'tool' ? `MCP${m.server ? ' · ' + m.server : ''} → AGENT${m.tool ? ' · ' + m.tool : ''}` : ({user:'VY',assistant:'ODPOVĚĎ MODELU'})[m.role] || m.role;
    box.append(element('span', 'role', label));
    let content = m.content;
    if (m.role === 'tool') { try { const data = JSON.parse(content); content = data.error || auditText(data); } catch {} }
    if (content) box.append(document.createTextNode(content));
    if (m.tool_calls?.length) box.append(element('p', 'tool-calls', `Model navrhuje nástroje: ${m.tool_calls.map(c => c.function.name.replace(/_[a-f0-9]{8}$/, '').replace('__', ' / ')).join(', ')}`));
    $('messages').append(box);
  }
  if (nearBottom) $('messages').scrollTop = $('messages').scrollHeight;
}
function renderEvents() {
  const filter = $('event-filter').value;
  const showTechnical = $('show-technical').checked;
  const visible = events.filter(e => !filter || e.kind.startsWith(filter)).map(e => ({event:e, info:auditEntry(e, events)})).filter(item => showTechnical || !item.info.technical).slice(-300);
  $('event-count').textContent = visible.length;
  const open = new Set([...$('events').querySelectorAll('details[open]')].map(e => e.dataset.id));
  const atBottom = $('events').parentElement.scrollHeight - $('events').parentElement.scrollTop - $('events').parentElement.clientHeight < 100;
  $('events').replaceChildren(...visible.map(({event:e, info}) => {
    const card = element('article', 'audit-card tone-' + info.tone);
    const heading = element('div', 'audit-card-heading');
    heading.append(element('strong', 'direction', info.direction), element('time', '', new Date(e.timestamp).toLocaleTimeString('cs-CZ')));
    card.append(heading, element('h3', '', info.title));
    if (info.body) card.append(element('div', 'audit-body', info.body));
    const {usage, note} = auditUsage(e, events);
    const stats = element('div', 'token-stats');
    for (const [key,label] of [['total_tokens','Celkem'],['input_tokens','Vstup'],['output_tokens','Výstup']]) {
      const cell = element('div'); cell.append(element('span','',label), element('strong','',usage[key] == null ? '—' : usage[key].toLocaleString('cs-CZ'))); stats.append(cell);
    }
    card.append(stats, element('p', 'token-note', note));
    const detail = element('details', 'audit-detail'); detail.dataset.id = String(e.id); detail.open = open.has(String(e.id));
    detail.append(element('summary', '', 'Technické podrobnosti · ' + e.kind));
    const fill = () => { if (detail.open && !detail.querySelector('pre')) detail.append(element('pre', '', JSON.stringify(e.payload, null, 2))); };
    detail.addEventListener('toggle', fill); fill(); card.append(detail); return card;
  }));
  if (atBottom) $('events').parentElement.scrollTop = $('events').parentElement.scrollHeight;
}
function renderApprovals(run) {
  const sig = JSON.stringify(run?.pending || []); if (sig === approvalSignature) return; approvalSignature = sig;
  $('approvals').replaceChildren();
  for (const p of run?.pending || []) {
    const box = element('div', 'approval');
    box.append(element('strong', '', 'Schválení nástroje'), element('p', '', `${p.server} / ${p.tool}`), element('pre', '', JSON.stringify(p.arguments, null, 2)));
    for (const [text, allowed] of [['Schválit volání', true], ['Odmítnout', false]]) {
      const b = element('button', allowed ? 'primary' : '', text);
      b.onclick = async () => { b.disabled = true; try { await api(`/runs/${run.id}/approvals/${p.id}`, {method: 'POST', body: JSON.stringify({allowed})}); await poll(); } catch(e) { notice(e.message); } finally { b.disabled = false; } }; box.append(b);
    }
    $('approvals').append(box);
  }
}
async function poll() {
  if (!cid || polling) return;
  polling = true; const requestedId = cid, requestedVersion = version;
  try {
    const result = await api(`/conversations/${cid}?after=${after}`);
    if (requestedId !== cid || requestedVersion !== version) return;
    currentRun = result.run;
    renderMessages(result.messages); renderApprovals(result.run);
    if (result.events.length) { events.push(...result.events); after = result.events.at(-1).id; renderEvents(); }
    const busy = result.run && ['running','approval'].includes(result.run.status);
    agentBusy = !!result.agent_busy;
    $('send').disabled = agentBusy || modelSwitchPending; $('cancel').hidden = !busy;
    $('quick-model').disabled = agentBusy || modelSwitchPending;
    $('run-status').textContent = ({running:'Agent pracuje…',approval:'Čeká na schválení',completed:'Dokončeno',failed:'Běh skončil chybou — podrobnosti v logu',cancelled:'Běh zastaven'})[result.run?.status] || 'Připraveno';
  } catch(e) { notice(e.message); } finally { polling = false; }
}
async function health() {
  try {
    const h = await api('/health');
    const external = h.provider !== 'ollama';
    $('model-badge').textContent = `${h.available ? '●' : '○'} ${h.provider === 'deepseek' ? 'DeepSeek' : external ? 'Externí API' : 'Ollama'}`;
    selectedModel = h.model;
    const modelNames = [...new Set([h.model, ...h.models])].sort((a,b) => a.localeCompare(b));
    $('quick-model').replaceChildren(...modelNames.map(name => { const option = element('option', '', name); option.value = name; return option; }));
    $('quick-model').value = h.model; agentBusy = h.busy;
    $('quick-model').disabled = agentBusy || modelSwitchPending;
    $('models').replaceChildren(...h.models.map(name => { const option = document.createElement('option'); option.value = name; return option; }));
    $('key-status').textContent = h.key_configured ? 'API klíč je k dispozici. Jeho hodnotu nezobrazujeme.' : 'Klíč není uložený ani nalezený v prostředí. API bez autentizace může fungovat i bez něj.';
    if (!h.available) notice(external ? 'Seznam modelů externího API se nepodařilo načíst. Zkontrolujte uloženou URL a klíč. Některé služby seznam modelů neposkytují.' : 'Ollama není dostupná. Spusťte ollama serve a poté obnovte stav.');
    else if (!external && !h.models.includes(h.model) && !h.models.includes(h.model + ':latest')) notice(`Model ${h.model} není stažený. Vyberte dostupný model v nastavení.`);
    return h;
  } catch(e) { notice(e.message); }
}
function providerFields() {
  const external = $('provider').value !== 'ollama';
  $('external-settings').hidden = !external; $('ollama-settings').hidden = external;
  $('deepseek-options').hidden = $('provider').value !== 'deepseek';
}
function chooseProvider() {
  const provider = $('provider').value;
  $('external-key').value = '';
  if (provider === 'deepseek') {
    $('external-base-url').value = 'https://api.deepseek.com';
    $('external-key-env').value = 'DEEPSEEK_API_KEY';
    $('model').value = 'deepseek-flash';
    $('models').replaceChildren(...['deepseek-flash', 'deepseek-v4-pro'].map(name => { const option = document.createElement('option'); option.value = name; return option; }));
  } else if (provider === settingsCache?.provider) {
    $('model').value = settingsCache.model; $('external-base-url').value = settingsCache.external_base_url; $('external-key-env').value = settingsCache.external_api_key_env;
  } else if (provider === 'openai_compatible') {
    $('external-base-url').value = 'https://api.openai.com/v1'; $('external-key-env').value = 'OPENAI_API_KEY'; $('model').value = ''; $('models').replaceChildren();
  } else {
    $('model').value = 'qwen2.5:0.5b'; $('models').replaceChildren();
  }
  $('key-status').textContent = 'Dostupnost klíče pro vybrané API ověříme po uložení nastavení.';
  providerFields();
}
async function loadSettings() {
  const s = await api('/settings'); settingsCache = s;
  $('provider').value = s.provider; providerFields();
  $('model').value = s.model; $('ollama-url').value = s.ollama_url; $('system-prompt').value = s.system_prompt;
  $('external-base-url').value = s.external_base_url; $('external-key-env').value = s.external_api_key_env;
  $('deepseek-thinking').checked = s.deepseek_thinking;
  $('max-steps').value = s.max_steps; $('approval-timeout').value = s.approval_timeout;
  renderServers(s.servers);
}
function renderServers(servers) {
  $('servers').replaceChildren(...servers.map(server => {
    const card = element('article', 'server-card'), info = element('div');
    info.append(element('h3', '', server.name), element('p', '', `${server.enabled ? 'Povolený' : 'Vypnutý'} · ${server.transport} · ${server.require_approval ? 'Schvalování zapnuto' : 'Automatické volání'}`), element('p', '', server.transport === 'stdio' ? [server.command, ...server.args].join(' ') : server.url));
    const actions = element('div', 'button-row');
    const test = element('button', '', 'Otestovat připojení');
    test.onclick = async () => {
      test.disabled = true;
      try {
        const result = await api(`/servers/${server.id}/test`, {method:'POST'});
        const target = $('server-test-result'); target.hidden = false;
        target.replaceChildren(element('h3', '', `MCP · ${server.name} → Agent`), element('p', '', 'Spojení funguje. Server nabízí tyto nástroje:'));
        for (const tool of result.tools) { const line = element('p'); line.append(element('strong', '', tool.name), document.createTextNode(' — ' + (tool.description || 'Bez popisu'))); target.append(line); }
        const show = element('button', '', 'Zobrazit komunikaci tohoto testu'); show.onclick = () => select(result.conversation_id); target.append(show);
        notice(`Připojeno: ${server.name}. Nalezeno ${result.tools.length} nástrojů.`); await history();
      } catch(e) { notice(e.message); } finally { test.disabled = false; }
    };
    const edit = element('button', '', 'Upravit'); edit.onclick = () => editServer(server);
    const toggle = element('button', '', server.enabled ? 'Vypnout' : 'Zapnout');
    toggle.onclick = async () => { try { await api(`/servers/${server.id}`, {method:'PUT',body:JSON.stringify({...server,enabled:!server.enabled})}); await loadSettings(); } catch(e) { notice(e.message); } };
    const remove = element('button', 'danger-button', 'Odebrat');
    remove.onclick = async () => { try { await api(`/servers/${server.id}`, {method:'DELETE'}); await loadSettings(); notice(`Server ${server.name} byl odebrán.`); } catch(e) { notice(e.message); } };
    actions.append(test, edit, toggle, remove); card.append(info, actions); return card;
  }));
  if (!servers.length) $('servers').append(element('p', 'hint', 'Zatím nemáte žádný MCP server. Přidejte první tlačítkem nahoře.'));
}
function transportFields() {
  const http = $('server-transport').value === 'streamable_http';
  $('stdio-fields').hidden = http; $('http-fields').hidden = !http;
  $('server-command').required = !http; $('server-url').required = http;
}
function mappingText(mapping) { return Object.entries(mapping || {}).map(([key,value]) => key + '=' + value).join('\n'); }
function parseMapping(value) {
  return Object.fromEntries(value.split('\n').filter(line => line.trim()).map(line => {
    const at = line.indexOf('='); if (at < 1 || !line.slice(at+1).trim()) throw new Error('Použijte formát NÁZEV=NÁZEV_PROMĚNNÉ, každý záznam na novém řádku.');
    return [line.slice(0,at).trim(),line.slice(at+1).trim()];
  }));
}
function editServer(server = null) {
  editingServer = server?.id || null; $('server-form').reset();
  $('server-form').hidden = false; $('server-form-title').textContent = server ? 'Upravit MCP server' : 'Nový MCP server';
  $('server-id').value = server?.id || ''; $('server-id').disabled = !!server;
  $('server-name').value = server?.name || ''; $('server-transport').value = server?.transport || 'stdio';
  $('server-command').value = server?.command || ''; $('server-args').value = (server?.args || []).join('\n');
  $('server-env').value = mappingText(server?.env); $('server-headers').value = mappingText(server?.headers);
  $('server-url').value = server?.url || ''; $('server-enabled').checked = server?.enabled ?? true; $('server-approval').checked = server?.require_approval ?? true;
  transportFields(); $('server-form').scrollIntoView({behavior:'smooth',block:'start'}); $('server-name').focus();
}
function view(name) {
  for (const section of document.querySelectorAll('.view')) section.hidden = section.id !== 'view-' + name;
  for (const b of document.querySelectorAll('.nav')) b.classList.toggle('active', b.dataset.view === name);
  $('page-title').textContent = ({chat:'Konverzace',servers:'MCP servery',settings:'Nastavení'})[name];
  if (name !== 'chat') {
    if (name === 'settings') $('settings-fields').disabled = true;
    loadSettings().catch(e => notice(e.message)).finally(() => { if (name === 'settings') $('settings-fields').disabled = false; });
  }
}
document.querySelectorAll('.nav').forEach(b => b.onclick = () => view(b.dataset.view));
$('new-chat').onclick = () => newChat().catch(e => notice(e.message));
$('refresh').onclick = () => { notice(); health(); };
$('quick-model').onchange = async () => {
  const wanted = $('quick-model').value;
  if (wanted === selectedModel) return;
  modelSwitchPending = true; $('quick-model').disabled = true; $('send').disabled = true;
  try {
    const result = await api('/model', {method:'PUT',body:JSON.stringify({model:wanted})});
    selectedModel = result.model;
    if (settingsCache?.provider === result.provider) settingsCache.model = result.model;
    if ($('provider').value === result.provider) $('model').value = result.model;
    notice(`Vybraný model: ${result.model}. Použije se pro další zprávu.`);
  } catch(e) { $('quick-model').value = selectedModel; notice(e.message); }
  finally { modelSwitchPending = false; $('quick-model').disabled = agentBusy; $('send').disabled = agentBusy; }
};
$('event-filter').onchange = renderEvents;
$('show-technical').onchange = renderEvents;
$('provider').onchange = chooseProvider;
$('server-transport').onchange = transportFields;
$('add-server').onclick = () => editServer();
$('server-form-cancel').onclick = () => { $('server-form').hidden = true; };
$('check-model').onclick = async () => { notice(); const h = await health(); if (h?.available) notice('Připojení funguje. Načteno ' + h.models.length + ' modelů.'); };
$('delete-key').onclick = async () => { try { await api('/model/key', {method:'DELETE'}); $('external-key').value = ''; await health(); notice('Lokálně uložený klíč byl smazán. Klíč z prostředí tím není změněn.'); } catch(e) { notice(e.message); } };
$('server-form').onsubmit = async e => {
  e.preventDefault();
  try {
    const http = $('server-transport').value === 'streamable_http';
    const server = {id:$('server-id').value.trim(),name:$('server-name').value.trim(),transport:$('server-transport').value,command:http?'':$('server-command').value.trim(),args:http?[]:$('server-args').value.split('\n').filter(a => a.length),env:http?{}:parseMapping($('server-env').value),url:http?$('server-url').value.trim():'',headers:http?parseMapping($('server-headers').value):{},enabled:$('server-enabled').checked,require_approval:$('server-approval').checked};
    await api(editingServer ? `/servers/${editingServer}` : '/servers', {method:editingServer?'PUT':'POST',body:JSON.stringify(server)});
    $('server-form').hidden = true; await loadSettings(); notice('MCP server uložen. Připojení můžete otestovat.');
  } catch(err) { notice(err.message); }
};
$('composer').onsubmit = async e => {
  e.preventDefault(); const text = $('prompt').value.trim(); if (!text) return;
  $('send').disabled = true;
  try { notice(); if (!cid) await newChat(); currentRun = await api(`/conversations/${cid}/messages`, {method:'POST',body:JSON.stringify({content:text})}); $('prompt').value = ''; await poll(); await history(); }
  catch(err) { notice(err.message); $('send').disabled = false; }
};
$('prompt').onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); if (!$('send').disabled) $('composer').requestSubmit(); } };
$('cancel').onclick = async () => { if (currentRun) try { await api(`/runs/${currentRun.id}/cancel`, {method:'POST'}); await poll(); } catch(e) { notice(e.message); } };
$('settings-form').onsubmit = async e => {
  e.preventDefault();
  try {
    const latest = await api('/settings');
    await api('/settings', {method:'PUT', body:JSON.stringify({...latest,provider:$('provider').value,model:$('model').value,ollama_url:$('ollama-url').value,external_base_url:$('external-base-url').value,external_api_key_env:$('external-key-env').value,deepseek_thinking:$('deepseek-thinking').checked,system_prompt:$('system-prompt').value,max_steps:Number($('max-steps').value),approval_timeout:Number($('approval-timeout').value)})});
    if ($('provider').value !== 'ollama' && $('external-key').value.trim()) {
      await api('/model/key', {method:'PUT',body:JSON.stringify({key:$('external-key').value.trim()})}); $('external-key').value = '';
    }
    notice('Nastavení uloženo.'); await health(); await loadSettings();
  } catch(err) { notice(err.message); }
};
$('export').onclick = async () => {
  if (!cid) return;
  try {
    const r = await fetch(`/api/conversations/${cid}/export`, {headers:{'X-Orchestrator-Token':token}});
    if (!r.ok) throw new Error('Export se nezdařil');
    const url = URL.createObjectURL(await r.blob()), a = document.createElement('a'); a.href = url; a.download = `audit-${cid}.jsonl`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch(e) { notice(e.message); }
};
(async () => {
  try { await health(); const items = await api('/conversations'); const saved = localStorage.getItem('orchestrator-conversation'); const item = items.find(i => i.id === saved) || items[0]; if (item) await select(item.id); else await newChat(); }
  catch(e) { notice(e.message); }
  setInterval(poll, 1000);
})();
