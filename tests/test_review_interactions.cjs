// Offline interaction checks using a minimal DOM; no browser/network required.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
class Node {
  constructor(tag, text='', cls='') { Object.assign(this,{tag,textContent:text,className:cls,children:[],listeners:{},disabled:false,value:'',attributes:{}}); }
  append(...nodes) { for (const node of nodes) { node.parent=this; this.children.push(node); } }
  prepend(node) { node.parent=this; this.children.unshift(node); }
  replaceChildren(...nodes) { this.children=[]; this.append(...nodes); }
  get childNodes() { return this.children; }
  get options() { return this.children; }
  setAttribute(k,v) { this.attributes[k]=v; }
  removeAttribute(k) { delete this.attributes[k]; }
  addEventListener(k,fn) { (this.listeners[k]??=[]).push(fn); }
  dispatchEvent(e) { e.target??=this; for(const fn of this.listeners[e.type]||[]) fn(e); if(e.bubbles) this.parent?.dispatchEvent(e); }
  querySelectorAll(selector) { const selectors=selector.split(',').map(s=>s.trim()); const result=[];
    for(const n of this.children) { if(selectors.some(s=>s[0]==='.' ? n.className.split(' ').includes(s.slice(1)) : n.tag===s)) result.push(n); result.push(...n.querySelectorAll(selector)); } return result; }
  querySelector(s) { return this.querySelectorAll(s)[0]; }
  closest(selector) { let n=this; while(n) { if(n.className.split(" ").includes(selector.slice(1))) return n; n=n.parent; } return null; }
  get classList() {
    return {contains: name => this.className.split(' ').includes(name), toggle: (name, on) => {
      const classes = new Set(this.className.split(' ').filter(Boolean));
      if (on) classes.add(name); else classes.delete(name);
      this.className = [...classes].join(' ');
    }};
  }
  setCustomValidity() {}
  scrollIntoView() {}
}
const nodes={}; const $=id=>nodes[id]??=new Node('div');
$('verify-property').append(new Node('option'));
const context={console, $, el:(...args)=>new Node(...args), setTimeout:()=>{}, confirm:()=>true,
  Event:class {constructor(type,options={}){this.type=type;Object.assign(this,options);}},
  crypto:require('node:crypto'), recordCache:new Map(),
  sourceText:'The Yamaha P-150 has 88 keys.', render:()=>{}, draft:{entities:[]}};
let inspections=0, confirmations=0, savedClaims, failOnce=false, rejectOnce=false, release;
context.request=async(url,options)=>{
  if(url.endsWith('/status')) return {ready:true,csrf:'test',properties:[{property_id:'P1',label:'keys'}]};
  if(url.startsWith('/entities/')) { inspections++; return {statements:[{property_id:'P1',statement:'s1',version:'v1',subject:'kb/Q1',value:'88',replaceable:true}]}; }
  const payload=JSON.parse(options.body);
  if(url === '/changes') {
    confirmations++; savedClaims=payload.claims;
    if(rejectOnce) { rejectOnce=false; const error=Error('Invalid unit'); error.status=400; throw error; }
    if(failOnce) { failOnce=false; throw Error('Update status uncertain'); }
    await new Promise(resolve=>release=resolve);
    return {entity_id:'Q1',operation_id:'p1',verified:true};
  }
  throw Error(url);
};
context.fetchRecord = qid => context.request(`/entities/${qid}`);
vm.createContext(context);
vm.runInContext(fs.readFileSync('frontend/review-plan.js','utf8'),context);
vm.runInContext(fs.readFileSync('frontend/rdf-review.js','utf8'),context);
const tick=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  await tick();
  const claim={value:'90',unit:'key',edited:true};
  const entity={name:'Yamaha P-150',review_match:'Q1',confirmed:true,properties:{keys:{label:'keys',property_id:'P1',value_type:'Quantity',claims:[claim]},maker:{property_id:'P6',claims:[{value:'Yamaha'}]}}};
  context.draft.entities=[entity];
  const card=new Node('details','','entity-card'), body=new Node('div'); card.append(body); $('results').append(card);
  context.attachEntityWriteControls(entity,body,card);
  const apply=card.querySelectorAll('button').find(b=>b.textContent==='Apply changes to QLever');
  const running=apply.onclick(); await tick();
  assert.equal(savedClaims.length,1,'untouched manufacturer must not be saved');
  assert.equal(savedClaims[0].expected_version,'v1'); assert.equal(savedClaims[0].action,'replace'); assert.equal(savedClaims[0].statement,'s1');
  assert.equal(apply.textContent,'Applying…'); assert.equal(apply.disabled,true);
  assert.match(card.querySelector('.save-status').textContent,/verifying/);
  release(); await running;
  assert.match(entity.save_message,/applied and verified/); assert.equal(claim.include_change,false);
  // A later edit is selectable after a successful save, with uncertain-write retry.
  claim.value='91'; claim.edited=true; claim.include_change=true; failOnce=true;
  card.dispatchEvent({type:'draftchange'});
  await apply.onclick(); assert.equal(apply.textContent,'Check previous update'); assert(entity.pending_save);
  claim.value='92'; // newer edit must not prevent resolving the prior operation
  const beforeRetry=inspections;
  const retry=apply.onclick(); await tick(); release(); await retry;
  assert.deepEqual(inspections,beforeRetry,"retry must retain the original request and statement IDs");
  assert.equal(claim.value,'92'); assert.equal(claim.include_change,true);
  assert.match(entity.save_message,/newer edits are still unsaved/);
  assert.equal(confirmations,3); assert.equal(entity.pending_save,null);
  // Validation rejection must allow correction, not trap the draft in retry mode.
  rejectOnce=true;
  await apply.onclick();
  assert.equal(entity.pending_save,null);
  assert.match(card.querySelector('.save-status').textContent,/Invalid unit/);
  claim.value='93';
  const corrected=apply.onclick(); await tick(); release(); await corrected;
  assert.equal(savedClaims[0].value,'93');
  assert.equal(entity.pending_save,null);
  // New records always add and include unedited extracted values.
  const newEntity={name:'New keyboard',confirmed:true,demo_added:true,properties:{keys:{property_id:'P1',label:'keys',claims:[{value:'61'}]}}};
  const payload=context.writePayload(newEntity,{statements:[]});
  assert.equal(payload.mode,'new'); assert.equal(payload.claims[0].action,'add');
  // Actual confirmation handler must expose progress and restore controls on failure.
  const appSource=fs.readFileSync('frontend/app.js','utf8');
  vm.runInContext(appSource.slice(appSource.indexOf('function recordPanel('),appSource.indexOf('// Compact mode')),context);
  let resolveMatch; const originalRequest=context.fetchRecord;
  context.fetchRecord=()=>new Promise(resolve=>resolveMatch=resolve);
  const matchEntity={}; let matched=false;
  const matchCard=new Node('details','','entity-card'); const editor=new Node('input'); matchCard.append(editor);
  const panel=context.recordPanel({id:'Q1'},matchEntity,()=>{matched=true;}); matchCard.append(panel);
  const button=panel.querySelector('button');
  const pendingMatch=button.onclick();
  assert.equal(button.textContent,'Confirming match…'); assert.equal(editor.disabled,true);
  assert.equal(matchCard.attributes['aria-busy'],'true');
  resolveMatch({name:'Keyboard'}); await pendingMatch;
  assert.equal(matched,true); assert.equal(editor.disabled,false); assert.equal(matchEntity.confirming_match,false);
  context.fetchRecord=async()=>{throw Error('offline');};
  await button.onclick(); assert.equal(button.disabled,false); assert.equal(button.textContent,'Confirm this match');
  context.fetchRecord=async()=>({name:'Korg SV-2 88'});
  const namedPanel=context.recordPanel({id:'Q34'}, {}, ()=>{});
  await tick();
  assert.equal(namedPanel.querySelector('strong').textContent,'Korg SV-2 88 (Q34)');
  context.fetchRecord=originalRequest;
  // Exercise the real render and confirmation handlers with compact-mode cards.
  context.window = {scrollY:450, scrollX:0, scrollTo({top}) {this.scrollY=top;}};
  context.recordCache = new Map();
  context.fetchRecord = async () => ({properties:[]});
  context.field = (label, value, change) => {
    const wrap = new Node('label', label), input = new Node('input');
    input.value = value; input.addEventListener('input', () => change(input.value));
    wrap.append(input); return wrap;
  };
  vm.runInContext(fs.readFileSync('frontend/comparison.js','utf8'), context);
  vm.runInContext(appSource.slice(appSource.indexOf('// Compact mode'), appSource.indexOf('$("density").onclick')), context);
  context.fetchRecord = async () => ({name:'Confirmed name', statements:[]});
  context.draft = {entities:Array.from({length:4}, (_, i) => ({
    name:`Keyboard ${i}`, subject_id:`Q${i+1}`, subject_candidates:[{id:`Q${i+1}`}], warnings:[],
    properties:{url:{property_id:'P5', label:'URL', value_type:'Url', claims:[{
      value:'https://example.com', evidence:'Source', warnings:[], value_candidates:[]
    }]}}
  }))};
  context.render(); await tick();
  let cards = $('results').querySelectorAll('.entity-card');
  assert($('results').classList.contains('compact'));
  assert(cards.every(card => !card.open));
  cards[2].open = true;
  cards[2].querySelector('.name-editor').open = true;
  cards[2].querySelector('.evidence-context').open = true;
  cards[2].querySelector('.save-options').open = true;
  $('results').scrollTop = 320;
  await cards[2].querySelectorAll('button').find(b => b.textContent==='Confirm this match').onclick();
  await tick();
  cards = $('results').querySelectorAll('.entity-card');
  assert.equal(cards[2].open, true, 'confirmed card must remain open');
  assert(cards.filter((_,i)=>i!==2).every(card=>!card.open), 'other cards must stay closed');
  for (const section of ['.name-editor','.evidence-context','.save-options','.match-choices']) {
    assert.equal(cards[2].querySelector(section).open, true, `${section} must stay open`);
  }
  assert.equal($('results').scrollTop,320);
  assert.equal(context.window.scrollY,450);
  // New-entity confirmation and changing names must retain the same card identity.
  cards[2].querySelectorAll('button').find(b=>b.textContent==='Confirm this is a new entity').onclick();
  cards = $('results').querySelectorAll('.entity-card');
  assert.equal(cards[2].open,true);
  context.setCompact(false);
  cards[1].open = false;
  context.render();
  cards = $('results').querySelectorAll('.entity-card');
  assert.equal($('results').classList.contains('compact'),false,'manual density choice must survive render');
  assert.equal(cards[1].open,false,'manually closed expanded card must stay closed');
  // A fresh extraction gets its own default layout instead of inheriting old UI state.
  context.draft = {entities:[context.draft.entities[0]]};
  context.render();
  assert.equal($('results').querySelector('.entity-card').open,true);
  console.log('Render state checks passed: confirmation, new entity, nested sections, density and scroll.');
  console.log('Match confirmation loading and failure recovery checks passed');
  console.log('Interaction checks passed: automatic replacement, selected-only writes, progress, success, second edit, uncertain retry, new entity.');
})().catch(error=>{console.error(error);process.exitCode=1;});
