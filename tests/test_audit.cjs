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
const usageEvent = (id,kind,payload) => ({id,kind,payload});
const tokenEvents = [
  usageEvent(10,'run.started',{}),
  usageEvent(11,'llm.request',{request_id:'first'}),
  usageEvent(12,'llm.response',{request_id:'first',body:JSON.stringify({prompt_eval_count:100,eval_count:20})}),
  usageEvent(13,'llm.request',{request_id:'second'}),
  usageEvent(14,'llm.response',{request_id:'second',body:JSON.stringify({usage:{prompt_tokens:200,completion_tokens:30,total_tokens:230}})}),
  usageEvent(15,'run.finished',{}),
];
assert.equal(context.auditUsage(tokenEvents[1],tokenEvents).usage.total_tokens,120);
assert.equal(context.auditUsage(tokenEvents[2],tokenEvents).usage.input_tokens,100);
assert.equal(context.auditUsage(tokenEvents[4],tokenEvents).usage.output_tokens,30);
let totals = context.auditUsage(tokenEvents[5],tokenEvents).usage;
assert.equal(totals.total_tokens,350);
assert.equal(totals.requests,2);
assert.equal(totals.complete,true);
assert.equal(context.auditUsage(events[3],events).usage.total_tokens,null);
const incomplete = [...tokenEvents.slice(0,4),usageEvent(16,'run.finished',{})];
totals = context.auditUsage(incomplete.at(-1),incomplete).usage;
assert.equal(totals.total_tokens,120);
assert.equal(totals.complete,false);
assert.equal(context.auditUsage(incomplete[3],incomplete).usage.total_tokens,null);
const laterRun = [...incomplete,usageEvent(17,'run.started',{}),usageEvent(18,'llm.response',{body:JSON.stringify({prompt_eval_count:999,eval_count:1})})];
assert.equal(context.auditUsage(incomplete[3],laterRun).usage.total_tokens,null);
console.log('Readable audit tests passed');
