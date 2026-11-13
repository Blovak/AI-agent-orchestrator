const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const context = vm.createContext({});
vm.runInContext(fs.readFileSync('orchestrator/static/audit.js', 'utf8'), context);
const event = (id, kind, message) => ({id, kind, payload:{server:'demo',message}});
const events = [
  event(1,'mcp.sent',{id:2,method:'tools/call',params:{name:'old',arguments:{a:1}}}),
  event(2,'mcp.received',{id:2,result:{content:[{type:'text',text:'old result'}]}}),
  event(3,'mcp.sent',{id:2,method:'tools/call',params:{name:'add',arguments:{a:28,b:47}}}),
  event(4,'mcp.received',{id:2,result:{content:[{type:'text',text:'75'}]}}),
];
let info = context.auditEntry(events[2], events);
assert.equal(info.direction, 'Agent → MCP · demo');
assert.match(info.body, /28/);
info = context.auditEntry(events[3], events);
assert.equal(info.direction, 'MCP · demo → Agent');
assert.equal(info.title, 'Výsledek nástroje add');
assert.equal(info.body, '75');
for (const body of [{message:{role:'assistant',content:'Výsledek je 75.'}}, {choices:[{message:{role:'assistant',content:'Výsledek je 75.'}}]}]) {
  info = context.auditEntry({kind:'llm.response',payload:{status:200,body:JSON.stringify(body)}}, []);
  assert.equal(info.direction, 'Model → Agent');
  assert.equal(info.body, 'Výsledek je 75.');
}
info = context.auditEntry(event(1,'mcp.sent',{id:1,method:'initialize'}), []);
assert.equal(info.technical, true);
console.log('Readable audit tests passed');
