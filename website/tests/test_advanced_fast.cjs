'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const AdvancedFast=require('../dist/advanced_fast.js'),AdvancedFilters=require('../dist/advanced_filters.js');
const source=fs.readFileSync(require.resolve('../dist/app.js'),'utf8');
const version={schema_version:1,source_file_sha256:'source',graph_content_sha256:'graph',clinical_content_sha256:'clinical',
  clinical_classification_content_sha256:'classification',advanced_fast_sha256:'digest'};
function mask(value){return 1<<AdvancedFast.bits.findIndex(bit=>bit.value===value);}
const data={...version,record_kind:'advanced_fast',vocabulary:AdvancedFast.vocabulary,
  nodes:['A','B'],reports:[[[mask('iii'),2,0,[0]],[mask('mucosal'),1,1,[1]]],[[mask('iv'),0,1,[0,1]]]],
  network:{comparison:[[[mask('iii'),2]],[[mask('iii'),0]]]}};
test('within-publication drilldown never combines evidence from distinct source populations',()=>{
  const query=AdvancedFast.mapEvidence(data,{stage:'iii',subtype:'mucosal'},true);
  assert.equal(query.summary.report_count,0);
  assert.equal(query.nodeIds.size,0);
  assert.equal(query.facets.find(f=>f.key==='stage').summary.report_count,1);
  assert.equal(query.facets.find(f=>f.key==='subtype').summary.result_count,2);
  assert.equal(AdvancedFast.mapEvidence(data,{stage:'iv'},true).summary.sample_count,1);
  assert.equal(AdvancedFast.mapEvidence(data,{stage:'expired-choice'},true).summary.report_count,0);
});
test('cold map panel and active node selection share one compact request, preserving the latest selection',async()=>{
  const requests=[],paints=[],updates=[];
  const controller={model:{comparisons:[{id:'comparison'}]},setAdvancedFilters(value){this.advanced=value;paints.push(value);}};
  let release;
  const ctx=vm.createContext({state:{advanced:AdvancedFilters.normalizeSelections({stage:'iv'})},
    AdvancedFilters,AdvancedFast,AdvancedFilterPanel:{mount(){return {update(v){updates.push(v);},destroy(){}};}},
    advancedChanged(){},tabAdvancedPanels:new Set(),treatmentMapController:controller,treatmentMapVersion:version,
    treatmentMapGraph:{},treatmentMapContent:'graph',preparedMapFilters:null,mapFilterRevision:0,list:v=>v||[],
    fetchJson(path,hash){requests.push([path,hash]);return new Promise(resolve=>{release=resolve;});}
  });
  for(const name of ['clinicalFilterOptions','mountTabAdvanced','hasPreparedMapFilters','loadMapFilters','mapFilterEvidence','syncTreatmentMapAdvanced']){
    const start=source.search(new RegExp('^  (?:async )?function '+name+'\\(','m'));
    assert(start>=0);
    const end=source.indexOf('\n  }',start)+4;
    vm.runInContext(source.slice(start,end),ctx);
  }
  const panel=ctx.mountTabAdvanced(null,null,'map-advanced',ctx.mapFilterEvidence);
  const first=ctx.syncTreatmentMapAdvanced();
  ctx.state.advanced=AdvancedFilters.normalizeSelections({stage:'iii'});
  const current=ctx.syncTreatmentMapAdvanced(),refresh=panel.refresh();
  assert.deepEqual(requests,[['./data/advanced_fast.json','digest']]);
  release(data);await Promise.all([refresh,current,first]);
  assert.equal(updates.at(-1).summary.result_count,2);
  assert.equal(paints.filter(item=>!item.pending).length,1);
  assert.deepEqual(controller.advanced.nodeIds,new Set(['A']));
  assert.equal(controller.advanced.matches.comparison.matched,true);
  assert.equal(controller.advanced.matches.comparison.specificity,0);
  panel.destroy();
  ctx.treatmentMapVersion={...version,clinical_content_sha256:'different'};
  await assert.rejects(ctx.mapFilterEvidence({},true),/another data release/);
});
