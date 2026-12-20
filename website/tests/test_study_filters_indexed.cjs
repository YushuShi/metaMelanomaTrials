'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),zlib=require('node:zlib'),vm=require('node:vm');
const Charts=require('../dist/app.js'),Filters=require('../dist/advanced_filters.js');
const base=path.resolve(__dirname,'../dist'),version=require('../dist/data/treatment_map_version.json');
const data=require('../dist/data/study_browse_default.json');
function bytes(name){
  const file=path.join(base,name);
  return fs.existsSync(file)?fs.readFileSync(file):zlib.gunzipSync(fs.readFileSync(file+'.gz'));
}
function worker(){
  const requests=[],messages=[];
  const ctx=vm.createContext({crypto:crypto.webcrypto,TextDecoder,URL,setTimeout,clearTimeout,console,
    fetch:async name=>{
      requests.push(name);
      const b=bytes(name);
      return {ok:true,arrayBuffer:async()=>b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength)};
    },postMessage:m=>messages.push(m)});
  ctx.self=ctx;
  ctx.importScripts=(...files)=>files.forEach(file=>vm.runInContext(bytes(file).toString(),ctx,{filename:file}));
  ctx.importScripts('study_filter_worker.js');
  const catalog={choices:data.catalog.choices};
  for(const k of ['ids','keys','labels'])catalog[k]=new Map(data.catalog[k]);
  return {requests,messages,init:v=>ctx.onmessage({data:{version:v,catalog}}),
    send:task=>ctx.onmessage({data:task})};
}
function task(ticket,endpoint,extra={}){
  return {ticket,expanded:false,changed:'endpoint',selection:{endpoint,measure:endpoint?Charts.defaultEffectMeasure(endpoint):'',
    trials_only:false,advanced:Filters.resetSelections(),comparator:'',intervention:'',raw:{},...extra}};
}
test('saved table, search, ordering and paging work without raw evidence',()=>{
  assert.ok(data.rows.every(r=>typeof r.prepared_is_trial==='boolean'&&Array.isArray(r.prepared_search)));
  const state={scopedSort:'author',scopedOrder:'desc'},rows=Charts.currentStudyRows(data.rows,null,state);
  assert.equal(rows,Charts.currentStudyRows(data.rows,null,{...state,scopedPage:2}));
  assert.notEqual(rows,Charts.currentStudyRows(data.rows,null,{...state,scopedOrder:'asc'}));
  const sample=data.rows.find(r=>r.prepared_trial.nct_label.startsWith('NCT'));
  const filtered=Charts.currentStudyRows(data.rows,null,{...state,studyTrialQuery:sample.prepared_trial.nct_label.split(';')[0]});
  assert.ok(filtered.includes(sample));
  assert.ok(Charts.studyTableCSV(filtered).includes(sample.study.title.replaceAll('"','""')));
});
test('worker checks the index hash and suppresses superseded responses',async()=>{
  const w=worker();
  await w.init({...version,study_filter_index_sha256:'a'.repeat(64)});
  await w.send(task(1,'overall_survival'));
  assert.match(w.messages.pop().error,/release changed/);
  await w.init(version);
  await Promise.all([w.send(task(2,'response')),w.send(task(3,'overall_survival'))]);
  assert.deepEqual(w.messages.map(m=>m.ticket),[3]);
  const result=w.messages.at(-1);
  assert.equal(result.error,undefined);
  const expected=JSON.parse(bytes('data/study_filters/endpoint_overall_survival.json'));
  assert.equal(Charts.studyTableCSV(result.rows),Charts.studyTableCSV(expected));
  assert.equal(w.requests.some(name=>name.includes('/part_')||name.includes('quantitative_')),false);
});
test('saved Trials Only menus count actual trial reports and clinical selections preserve the table denominator',()=>{
  const menus=require('../dist/data/study_facets.json');
  const trial=data.rows.filter(r=>r.prepared_is_trial);
  for(const [name,rows] of [['trials',trial],['all',data.rows]]){
    for(const field of menus[name]){
      assert.equal(field.options[0].count,rows.length);
      for(const opt of field.choices.filter(choice=>choice.available)){
        const view=menus.views[JSON.stringify([name==='trials',field.key,opt.value])];
        const payload=bytes('data/study_filters/'+view.file+'.json');
        assert.equal(crypto.createHash('sha256').update(payload).digest('hex'),view.sha256);
        const actual=JSON.parse(payload).rows;
        assert.equal(actual.length,opt.count);
        if(name==='trials')assert.ok(actual.every(r=>r.prepared_is_trial));
      }
    }
  }
});
