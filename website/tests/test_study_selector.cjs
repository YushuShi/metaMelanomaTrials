'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const selector=require('../dist/study_selector.js'),charts=require('../dist/app.js'),
  indirect=require('../dist/study_indirect.js'),groups=require('../dist/treatment_groups.js');
const labels=new Map([['nivolumab','Nivolumab'],['ipilimumab','Ipilimumab']]);
const choices=['Nivolumab','Ipilimumab','Pembrolizumab','Nivolumab + Ipilimumab'].map((label,i)=>({label,value:'exact'+i}));
const catalog={choices,labels:new Map(choices.map(({value,label})=>[value,label])),
  keys:new Map(choices.map(({value,label})=>[value,indirect.studyKey(charts.regimenDescription(label))]))};
catalog.ids=new Map([...catalog.keys].map(([id,key])=>[key,id]));
const raw=[
  {kind:'treatment_comparison',comparator_label:'Ipilimumab',intervention_label:'Nivolumab'},
  {kind:'treatment_comparison',comparator_label:'Nivolumab',intervention_label:'Nivolumab + Ipilimumab',additional_intervention_ids:['ipilimumab']},
  {kind:'treatment_comparison',comparator_label:'Dacarbazine',intervention_label:'Nivolumab → Ipilimumab'},
  {kind:'treatment_comparison',comparator_label:'Observation',intervention_label:'BRAF inhibitor'},
  {kind:'single_arm',intervention_label:'Pembrolizumab'},
  {kind:'single_arm',intervention_label:'Axitinib + Toripalimab'}
].map((row,i)=>({...row,comparison_id:String(i)}));
const packed=JSON.parse(JSON.stringify(raw.map(row=>selector.pack(row,labels))));
function selection(c,i){
  const convert=value=>catalog.labels.has(value)?'exact-regimen:'+catalog.keys.get(value):value;
  return {raw:{comparator:c,intervention:i},comparator:convert(c),intervention:convert(i),treatment_labels:labels};
}
test('stored arms preserve direction, canonical identity, class and legacy matches',()=>{
  for(const c of ['','exact0','exact1','__single_arm__','treatment-class:pd1','treatment-class:agent:nivolumab']){
    for(const i of ['','exact0','exact1','exact3','treatment-class:pd1','treatment-class:agent:ipilimumab','ipilimumab','missing']){
      const {comparator,intervention}=selection(c,i);
      raw.forEach((row,j)=>assert.equal(selector.matches(packed[j],comparator,intervention),
        charts.comparatorSelectionMatches(row,comparator,labels)&&charts.interventionSelectionMatches(row,intervention,labels)));
    }
  }
});
test('the worker returns both original picker trees and retains indirect pairs',()=>{
  for(const [c,i,changed] of [['','',''],['exact0','exact1','intervention'],['exact1','exact0','comparator'],
    ['treatment-class:agent:ipilimumab','treatment-class:agent:nivolumab','intervention'],
    ['__single_arm__','treatment-class:braf','comparator'],['__single_arm__','treatment-class:braf','intervention']]){
    const query=selection(c,i),out=selector.choices(packed,query,changed,catalog);
    const source=charts.constrainStudyGroups(raw,query,changed),captions=charts.comparatorGroupLabels(raw);
    const expected=source.comparator_options.map(row=>({...row,label:captions.get(row.value)||row.label}));
    const ids=[c,i].every(id=>catalog.labels.has(id))?[c,i]:charts.exactBrowsePair(raw,source.selection)?.map(key=>catalog.ids.get(key));
    assert.deepEqual(out.pair,ids?.every(Boolean)?ids:null);
    assert.equal(out.comparator,source.selection.comparator);
    assert.equal(out.intervention,source.selection.intervention);
    assert.deepEqual(out.selectors.comparator,indirect.pickerTree(expected,catalog,groups,'comparator'));
    assert.deepEqual(out.selectors.intervention,indirect.pickerTree(source.intervention_options,catalog,groups,'intervention'));
    const again=selector.choices(packed,query,changed,catalog);
    assert.equal(again.selectors.comparator,out.selectors.comparator);
    assert.equal(again.selectors.intervention,out.selectors.intervention);
  }
});
