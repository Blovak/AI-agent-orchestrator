const $ = id => document.getElementById(id);
const token = document.querySelector('meta[name="orchestrator-token"]').content;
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
    box.append(element('span', 'role', ({user:'VY',assistant:'ORCHESTRATOR',tool:'VÝSLEDEK NÁSTROJE'})[m.role] || m.role));
    if (m.content) box.append(document.createTextNode(m.content));
    if (m.tool_calls?.length) box.append(element('p', 'tool-calls', `Volání nástrojů: ${m.tool_calls.length} · podrobnosti v auditu`));
    $('messages').append(box);
  }
  if (nearBottom) $('messages').scrollTop = $('messages').scrollHeight;
}
function renderEvents() {
  const filter = $('event-filter').value;
  $('event-count').textContent = events.length;
  const open = new Set([...$('events').querySelectorAll('details[open]')].map(e => e.dataset.id));
  $('events').replaceChildren(...events.filter(e => !filter || e.kind.startsWith(filter)).slice(-300).reverse().map(e => {
    const d = element('details', 'event' + (e.kind.includes('error') ? ' error' : '')); d.dataset.id = String(e.id); d.open = open.has(String(e.id));
    const summary = element('summary', '', e.kind + (e.payload.server ? ' · ' + e.payload.server : ''));
    summary.append(element('time', '', new Date(e.timestamp).toLocaleTimeString('cs-CZ'))); d.append(summary);
    // Large LLM/MCP payloads are expanded only when requested.
    const fill = () => { if (d.open && !d.querySelector('pre')) d.append(element('pre', '', JSON.stringify(e.payload, null, 2))); };
    d.addEventListener('toggle', fill); fill(); return d;
  }));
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
    $('send').disabled = !!busy; $('cancel').hidden = !busy;
    $('run-status').textContent = ({running:'Agent pracuje…',approval:'Čeká na schválení',completed:'Dokončeno',failed:'Běh skončil chybou — podrobnosti v logu',cancelled:'Běh zastaven'})[result.run?.status] || 'Připraveno';
  } catch(e) { notice(e.message); } finally { polling = false; }
}
async function health() {
  try {
    const h = await api('/health'); $('model-badge').textContent = h.ollama ? '● ' + h.model : '○ Ollama nedostupná';
    $('models').replaceChildren(...h.models.map(name => { const option = document.createElement('option'); option.value = name; return option; }));
    if (!h.ollama) notice('Ollama není dostupná. Spusťte ollama serve a poté obnovte stav.');
    else if (!h.models.includes(h.model) && !h.models.includes(h.model + ':latest')) notice(`Model ${h.model} není stažený. Vyberte dostupný model v nastavení.`);
  } catch(e) { notice(e.message); }
}
async function loadSettings() {
  const s = await api('/settings');
  $('model').value = s.model; $('ollama-url').value = s.ollama_url; $('system-prompt').value = s.system_prompt;
  $('max-steps').value = s.max_steps; $('approval-timeout').value = s.approval_timeout; $('server-json').value = JSON.stringify(s.servers, null, 2);
  $('servers').replaceChildren(...s.servers.map(server => {
    const card = element('article', 'server-card'), info = element('div');
    info.append(element('h3', '', server.name), element('p', '', `${server.enabled ? 'Povolený' : 'Vypnutý'} · ${server.transport} · ${server.require_approval ? 'Schvalování zapnuto' : 'Automatické volání'}`), element('p', '', server.transport === 'stdio' ? [server.command, ...server.args].join(' ') : server.url));
    const b = element('button', '', 'Otestovat připojení');
    b.onclick = async () => { b.disabled = true; try { const result = await api(`/servers/${server.id}/test`, {method:'POST'}); $('server-result').hidden = false; $('server-result').textContent = JSON.stringify(result, null, 2); notice(`Připojeno. Dostupné nástroje: ${result.tools.map(t => t.name).join(', ')}. Test je uložený v historii.`); await history(); } catch(e) { notice(e.message); } finally { b.disabled = false; } };
    card.append(info, b); return card;
  }));
}
function view(name) {
  for (const section of document.querySelectorAll('.view')) section.hidden = section.id !== 'view-' + name;
  for (const b of document.querySelectorAll('.nav')) b.classList.toggle('active', b.dataset.view === name);
  $('page-title').textContent = ({chat:'Konverzace',servers:'MCP servery',settings:'Nastavení'})[name];
  if (name !== 'chat') loadSettings().catch(e => notice(e.message));
}
document.querySelectorAll('.nav').forEach(b => b.onclick = () => view(b.dataset.view));
$('new-chat').onclick = () => newChat().catch(e => notice(e.message));
$('refresh').onclick = () => { notice(); health(); };
$('event-filter').onchange = renderEvents;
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
    await api('/settings', {method:'PUT', body:JSON.stringify({model:$('model').value,ollama_url:$('ollama-url').value,system_prompt:$('system-prompt').value,max_steps:Number($('max-steps').value),approval_timeout:Number($('approval-timeout').value),servers:JSON.parse($('server-json').value)})});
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
