// Lightweight interaction checks: execute the shipped script with a minimal DOM, no browser packages.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const html = fs.readFileSync(process.argv[2], 'utf8');
const script = html.split('<script>')[1].split('</script>')[0];
const elements = new Map();
class Element {
  constructor(tag='div') {
    this.tagName=tag; this.children=[]; this.dataset={}; this.attributes={}; this.value='';
    this.hidden=false; this.disabled=false; this.open=false; this.selectionStart=0; this._text='';
  }
  set textContent(value) { this._text=String(value); this.children=[]; }
  get textContent() { return this._text+this.children.map(child=>child.textContent||'').join(''); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this._text=''; this.children=[...children]; }
  setAttribute(key,value) { this.attributes[key]=String(value); }
  removeAttribute(key) { delete this.attributes[key]; }
  setSelectionRange(start,end) { this.selectionStart=start; this.selectionEnd=end; }
  focus() { document.activeElement=this; }
  click() { this.onclick?.({preventDefault(){}}); }
  showModal() { this.open=true; }
  close() { this.open=false; }
  reset() {}
  requestSubmit() { this.onsubmit?.({preventDefault(){}}); }
  closest() { return this; }
  querySelectorAll(selector) {
    const descendants=this.children.flatMap(child=>[child,...child.querySelectorAll?.('*')||[]]);
    return selector==='input:checked'?descendants.filter(child=>child.tagName==='input'&&child.checked):descendants;
  }
}
for (const match of html.matchAll(/<([a-z]+)\b([^>]*)>/g)) {
  const id=/\bid="([^"]+)"/.exec(match[2])?.[1];
  if(!id) continue;
  const element=new Element(match[1]); element.id=id; element.hidden=/\bhidden\b/.test(match[2]);
  const workspace=/data-workspace="([^"]+)"/.exec(match[2])?.[1];
  if(workspace)element.dataset.workspace=workspace;
  elements.set(id,element);
}
const tabs=['ask','explore','documents'].map(name=>elements.get('tab-'+name));
const closers=['registration','inspection'].map(name=>{
  const element=new Element('button');element.dataset.close=name;return element;
});
const document={
  documentElement:{dataset:{}},
  getElementById(id){assert(elements.has(id),'Unknown DOM ID: '+id);return elements.get(id)},
  createElement(tag){return new Element(tag)},
  querySelectorAll(selector){return selector==='[data-workspace]'?tabs:closers},
  addEventListener(){},
};
const media={matches:false,addEventListener(type,callback){this.changed=callback}};
const storage=new Map();
const sent=[];
const fetched=[];
const fixture={view:{source:'synthetic',view:'public'},profile_sha256:'a'.repeat(64),
  explore:{enabled:true,relations:[{name:'contextual_link',description:'A configured seed witness'}]},
  resources:[
    {id:'1'.repeat(32),digest:'a'.repeat(64),version:1,title:'Twin notes',contributor:'Alice',kind:'note',review:'contributed',eligible:true,retained:false,expires_at:'3000-01-01T00:00:00Z'},
    {id:'2'.repeat(32),digest:'b'.repeat(64),version:1,title:'Twin notes',contributor:'Bob',kind:'reference',review:'reviewed',eligible:true,retained:true,expires_at:null},
    {id:'3'.repeat(32),digest:'c'.repeat(64),version:1,title:'Inactive notes',contributor:'Cara',kind:'note',review:'contributed',eligible:false,retained:false,expires_at:'3000-01-01T00:00:00Z'},
  ]};
let deferredSubmit=null;
let runSnapshot={state:'Complete',result:{status:'complete',run_id:'a'.repeat(32),message:'A grounded result.',answer:{values:true,evidence:{view:{source:'synthetic',view:'public'},key:'receipt'}},files:['query.rq'],configured_context:[]}};
const context=vm.createContext({document,console,Date,Promise,Set,
  window:{matchMedia(){return media},addEventListener(){}},location:{hash:''},
  history:{replaceState(){}},
  localStorage:{getItem:key=>storage.get(key),setItem:(key,value)=>storage.set(key,value)},
  setInterval(){},setTimeout,
  async fetch(path,options={}){
    fetched.push(path);
    let data=fixture;
    if(path==='/api/ask'||path==='/api/explore'){
      sent.push(JSON.parse(options.body));data=deferredSubmit?await deferredSubmit:{run_id:'a'.repeat(32)};
    }else if(path.includes('/api/runs/'))data=runSnapshot;
    return {ok:true,async json(){return data},async text(){return 'ASK { }'}};
  },
});
vm.runInContext(script+`\nglobalThis.checks={setTheme,workspace,filteredDocuments,mentionAt,referencePayload,
  removeReference,selectDocument,menu,run,refresh,renderResult,
  get references(){return references}};`,context);
const checks=context.checks;
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const input=elements.get('question');
function type(value){input.value=value;input.setSelectionRange(value.length,value.length);input.oninput()}
function key(value){let prevented=false;input.onkeydown({key:value,preventDefault(){prevented=true}});return prevented}

(async()=>{
  await tick();
  // System default, instant switching, stored preference, and subsequent OS changes.
  assert.equal(elements.get('theme').value,'system');assert.equal(document.documentElement.dataset.theme,'light');
  checks.setTheme('dark');assert.equal(document.documentElement.dataset.theme,'dark');
  checks.setTheme('light');media.matches=true;media.changed();assert.equal(document.documentElement.dataset.theme,'light');
  checks.setTheme('system');assert.equal(document.documentElement.dataset.theme,'dark');
  media.matches=false;media.changed();assert.equal(document.documentElement.dataset.theme,'light');
  assert.equal(storage.get('ariadne-theme'),'system');

  // Distinct workspaces, keyboard tab navigation, and preserved selection state.
  tabs[2].click();assert.equal(elements.get('workspace-documents').hidden,false);
  assert.equal(elements.get('workspace-ask').hidden,true);assert.equal(tabs[2].attributes['aria-selected'],'true');
  tabs[2].onkeydown({key:'ArrowLeft',preventDefault(){}});assert.equal(elements.get('workspace-explore').hidden,false);
  tabs[0].click();assert.equal(elements.get('workspace-explore').hidden,true);
  assert.equal(elements.get('workspace-ask').hidden,false);

  // Autocomplete identifies twins by immutable IDs; inactive resources never enter the menu.
  type('Human question @Twin');const menu=elements.get('document-menu');
  assert.equal(menu.children.length,2);assert(menu.children[0].textContent.includes('Alice'));
  assert(menu.children[1].textContent.includes('#22222222'));assert.equal(input.attributes['aria-expanded'],'true');
  assert(key('ArrowDown'));assert.equal(input.attributes['aria-activedescendant'],'document-option-1');
  assert(key('Enter'));assert.equal(checks.references[0].id,'2'.repeat(32));assert.equal(input.value,'Human question ');
  assert(menu.hidden);assert.equal(elements.get('chips').children.length,1);

  // Mouse selection and removing one exact chip leave the other same-title resource attached.
  type('Human question @Twin');menu.children[0].onclick();assert.equal(checks.references.length,2);
  const chip=elements.get('chips').children.find(item=>item.textContent.includes('#11111111'));
  chip.children[1].onclick();assert.equal(checks.references.length,1);assert.equal(checks.references[0].id,'2'.repeat(32));
  const payload=JSON.parse(JSON.stringify(checks.referencePayload()));
  assert.deepEqual(payload,[{resource_id:'2'.repeat(32),digest:'b'.repeat(64),version:1}]);
  assert(!('title' in payload[0]));
  type('Human question @Nobody');assert(menu.textContent.includes('No eligible documents'));
  assert(key('Escape'));assert(menu.hidden);

  // Filters combine title/contributor, kind and review; registration/inspection have native dialogs.
  assert.equal(checks.filteredDocuments(fixture.resources,'Bob','reference','reviewed').length,1);
  assert.equal(checks.filteredDocuments(fixture.resources,'Twin','skill','').length,0);
  elements.get('document-search').value='Alice';elements.get('document-search').oninput();
  assert.equal(elements.get('document-list').children.length,1);
  elements.get('new-document').click();assert(elements.get('registration').open);
  closers[0].click();assert(!elements.get('registration').open);

  // Actual shipped submission sends IDs/digests, never theme settings or display names.
  input.value='Human question';await checks.run('ask');
  assert.equal(sent[0].document_references[0].resource_id,'2'.repeat(32));
  assert(!('theme' in sent[0]));assert.equal(elements.get('ask-answer').textContent,'A grounded result.');
  assert.equal(elements.get('ask-query').textContent,'ASK { }');
  assert(!elements.get('ask-query-details').hidden);assert(!elements.get('ask-result-details').hidden);
  fixture.resources[1].eligible=false;const beforeInvalid=sent.length;
  await checks.run('ask');assert.equal(sent.length,beforeInvalid);
  assert(elements.get('ask-output').hidden);assert(elements.get('ask-query-details').hidden);
  assert(elements.get('ask-result-details').hidden);assert(elements.get('ask-error').textContent.includes('no longer eligible'));
  fixture.resources[1].eligible=true;
  checks.removeReference('2'.repeat(32));await checks.run('ask');
  assert.equal(sent[1].document_references.length,0);
  const relationInput=elements.get('relation-options').querySelectorAll('*').find(item=>item.tagName==='input');
  relationInput.checked=true;
  runSnapshot={state:'Complete',result:{status:'complete',run_id:'a'.repeat(32),message:'Configured witness report.',investigation:{probes:2},configured_context:[]}};
  await checks.run('explore');
  assert.deepEqual(sent[2].relations,['contextual_link']);assert(!('objective' in sent[2]));
  assert.equal(elements.get('explore-answer').textContent,'Configured witness report.');

  // Loading, server failure and document expiration have distinct visible states.
  let release;deferredSubmit=new Promise(resolve=>{release=resolve});
  const pending=checks.run('ask');await tick();
  assert.equal(elements.get('ask-state').dataset.busy,'true');assert(elements.get('ask').disabled);
  assert(elements.get('ask-query-details').hidden);assert(elements.get('ask-result-details').hidden);
  runSnapshot={state:'Failed',result:{status:'invalid_reference',run_id:'a'.repeat(32),message:'Document expired; attach an eligible resource.'}};
  release({run_id:'a'.repeat(32)});await pending;
  assert.equal(elements.get('ask-state').dataset.busy,'false');assert(!elements.get('ask').disabled);
  assert(elements.get('ask-error').textContent.includes('expired'));assert(!elements.get('ask-error').hidden);
  assert(elements.get('ask-answer').hidden);assert.equal(elements.get('ask-answer').textContent,'');
  assert(elements.get('ask-query-details').hidden);assert(elements.get('ask-result-details').hidden);
  deferredSubmit=null;

  // Proposal failures show one concise error, separate diagnostics, and no execution/evidence panels.
  const fetchCount=fetched.length;
  for(const result of [
    {status:'invalid_proposal',message:"Model proposal failed intent validation: answer requires 'op'. No SPARQL was executed.",diagnostics:[{path:'answer',code:'union_tag_not_found'}]},
    {status:'model_error',category:'model_truncated',message:'Model generation reached its token limit; the proposal was not accepted.'},
    {status:'model_error',message:'Model endpoint unreachable'},
  ]){
    await checks.renderResult('ask',result);
    assert.equal(elements.get('ask-error').textContent,result.message);
    assert.equal(elements.get('ask-answer').textContent,'');assert(elements.get('ask-answer').hidden);
    assert(elements.get('ask-query-details').hidden);assert(elements.get('ask-result-details').hidden);
    assert.equal(elements.get('ask-query').textContent,'');assert.equal(elements.get('ask-result').textContent,'');
    assert.equal(elements.get('ask-diagnostics-details').hidden,!result.diagnostics);
  }
  await checks.renderResult('ask',{status:'unsupported',message:'Document synthesis is not supported yet.'});
  assert.equal(elements.get('ask-answer').textContent,'Document synthesis is not supported yet.');
  assert(!elements.get('ask-answer').hidden);assert(elements.get('ask-error').hidden);
  assert(elements.get('ask-query-details').hidden);assert(elements.get('ask-result-details').hidden);
  assert(elements.get('ask-diagnostics-details').hidden);
  // Even a complete label without an execution receipt/artifact must not imply executed SPARQL.
  await checks.renderResult('ask',{status:'complete',message:'No execution artifact.',answer:{values:true},files:[]});
  assert(elements.get('ask-query-details').hidden);assert(elements.get('ask-result-details').hidden);
  assert.equal(fetched.length,fetchCount);
  const grounding={stage:'intent_validation',proposal_kind:'needs_user',universal_skill:{id:'universal-sparql',version:'1.1',supplied:true},model:{finish_reason:'stop'},sparql:{dispatch_attempts:0,validated_answer:false}};
  await checks.renderResult('ask',{status:'needs_user',message:'Which interpretation?',grounding_diagnostics:grounding});
  assert(!elements.get('ask-grounding-details').hidden);
  assert.equal(elements.get('ask-grounding').textContent,JSON.stringify(grounding,null,2));
  assert(elements.get('ask-error').hidden);assert(elements.get('ask-query-details').hidden);
  await checks.renderResult('ask',{status:'unsupported',message:'Document synthesis is unsupported.'});
  assert(elements.get('ask-grounding-details').hidden);assert.equal(elements.get('ask-grounding').textContent,'');

  fixture.explore.enabled=false;await checks.refresh();assert(elements.get('explore').disabled);
  assert(elements.get('explore-qualification').textContent.includes('disabled'));

  // Data is rendered as text. A title that resembles HTML remains literal text.
  await checks.renderResult('ask',{status:'needs_user',message:'Clarification needed',configured_context:[{
    title:'<img src=x onerror=alert(1)>',contributor:'Researcher',review:'contributed',locator:'chars:0:4',resource_id:'4'.repeat(32),text:'<script>untrusted</script>'}]});
  assert(elements.get('ask-context').textContent.includes('<script>untrusted</script>'));
  console.log('Theme, workspaces, autocomplete, chips, immutable payloads, filters, loading, errors and text rendering: passed.');
})().catch(error=>{console.error(error);process.exitCode=1});
