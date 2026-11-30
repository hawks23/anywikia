// Exercise the real input handlers without a browser or network.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('frontend/app.js', 'utf8');
const inputCode = source.slice(source.indexOf('let pendingFile'), source.indexOf('$("download").onclick'));

function setup() {
  const nodes = {};
  const calls = [];
  const context = {
    $: id => nodes[id] ??= {value:'', disabled:false, textContent:'', listeners:{},
      addEventListener(type, fn) { this.listeners[type] = fn; },
      dispatchEvent() {}, classList:{toggle() {}}},
    request: async (url, options) => {
      calls.push({url, options});
      if (url.endsWith('/status')) return {csrf:'token'};
      if (url === '/ocr') return {text:'Page 1\nKeyboard has 88 keys.'};
      return {entities:[]};
    },
    FormData: class { append(name, file) { this[name] = file; } },
    Event: class {}, confirm:()=>true, setInterval:()=>1, clearInterval:()=>{},
    structuredClone, Date, original:null, draft:null, sourceText:'', render:()=>{},
  };
  vm.createContext(context);
  vm.runInContext(inputCode, context);
  return {context, nodes, calls};
}

(async () => {
  let {context, nodes, calls} = setup();
  context.$('source').value = 'Typed text';
  await context.startExtraction();
  assert.deepEqual(calls.map(c=>c.url), ['/extract', '/match']);
  assert.equal(JSON.parse(calls[0].options.body).text, 'Typed text');

  ({context, nodes, calls} = setup());
  const file = {name:'manual.pdf', size:100};
  await context.startExtraction(file);
  assert.deepEqual(calls.map(c=>c.url), ['/status', '/ocr', '/extract', '/match']);
  assert.equal(calls[1].options.body.file, file);
  assert.equal(calls[1].options.headers['X-Anywikia-CSRF'], 'token');
  assert.equal(JSON.parse(calls[2].options.body).text, nodes.source.value);
  assert.equal(context.sourceText, nodes.source.value);
  assert.equal(nodes.run.disabled, false);

  ({context, nodes, calls} = setup());
  context.request = async url => { calls.push(url); if(url.endsWith('/status')) return {csrf:'token'}; throw Error('OCR unavailable'); };
  await context.startExtraction(file);
  assert.deepEqual(calls, ['/status', '/ocr']);
  assert.equal(nodes.status.textContent, 'OCR unavailable');
  assert.equal(nodes.run.disabled, false);

  ({context, nodes, calls} = setup());
  context.request = async url => { calls.push(url); return url.endsWith('/status') ? {csrf:'token'} : {text:'x'.repeat(20001)}; };
  await context.startExtraction(file);
  assert.equal(nodes.source.value.length, 20001);
  assert.equal(calls.includes('/extract'), false);
  assert.match(nodes.status.textContent, /20,000/);

  ({context, nodes, calls} = setup());
  await context.startExtraction({name:'bad.exe', size:20});
  assert.equal(calls.length, 0);
  context.draft = {entities:[{name:'existing review'}]};
  context.confirm = () => false;
  await context.startExtraction(file);
  assert.equal(calls.length, 0);
  assert.equal(context.draft.entities[0].name, 'existing review');

  // Selecting or dropping only queues a file; clicking starts the pipeline.
  ({context, nodes, calls} = setup());
  nodes['source-file'].listeners.change({target:{files:[file]}});
  assert.equal(calls.length, 0);
  assert.match(nodes.status.textContent, /selected/);
  await nodes.run.onclick();
  assert.deepEqual(calls.map(c=>c.url), ['/status', '/ocr', '/extract', '/match']);
  ({context, nodes, calls} = setup());
  nodes['upload-zone'].listeners.drop({preventDefault(){},dataTransfer:{files:[file]}});
  assert.equal(calls.length, 0);
  await nodes.run.onclick();
  assert.deepEqual(calls.map(c=>c.url), ['/status', '/ocr', '/extract', '/match']);

  // The page reports the active stage while the request is in progress.
  ({context, nodes, calls} = setup());
  const stages = [];
  const request = context.request;
  context.request = async (url, options) => {
    stages.push([url, nodes.status.textContent]);
    return request(url, options);
  };
  await context.startExtraction(file);
  assert.match(stages.find(([url]) => url === '/ocr')[1], /OCR running/);
  assert.match(stages.find(([url]) => url === '/extract')[1], /Extraction running/);
  assert.match(stages.find(([url]) => url === '/match')[1], /Matching running/);
  console.log('Source input checks passed: text, upload, drop, OCR failure, length limit and draft protection.');
})().catch(error => { console.error(error); process.exitCode = 1; });
