'use strict';
// Full-snapshot equivalence check, run with
// node --max-old-space-size=6144 website/scripts/advanced_fast.cjs --verify
const assert=require('node:assert/strict');
const fast=require('../dist/advanced_fast.js'),engine=require('../dist/advanced_filters.js'),studies=require('../dist/treatment_node_studies.js');
function checkBindings(source,restored){
  for(const name of ['results','samples']){
    const table=source[name];
    assert.equal(Object.keys(restored[name]).length,Object.keys(table).length);
    for(const [id,original] of Object.entries(table)){
      const {raw_population_label,raw_population_scope,...binding}=original;
      assert.deepEqual(restored[name][id],binding);
    }
  }
  for(const [id,profile] of Object.entries(source.profiles)){
    const out=restored.profiles[id];
    assert.equal(out.cross_setting_comparison,profile.cross_setting_comparison);
    assert.deepEqual(out.independence,profile.independence);
    for(const name of ['fields','arm_settings']){
      assert.deepEqual(Object.keys(out[name]).sort(),Object.keys(profile[name]).sort());
      for(const [key,{details,...original}] of Object.entries(profile[name]))assert.deepEqual(out[name][key],original);
    }
  }
}
function checkNetwork(comparisons,options,selected,actual){
  const keys=Object.keys(selected).filter(k=>selected[k]!=='all');
  for(const {id,analysis} of comparisons){
    const groups=analysis?.network_arm_filter_bindings||[analysis?.filter_bindings||[]];
    const best=groups.map(group=>group.filter(row=>engine.resultMatches(row,selected,options)).map(row=>{
      const fields=engine.resultClassification(row,options)?.fields||{};
      return keys.filter(key=>fields[key]?.status==='supported'&&!fields[key].inherited_from);
    }).sort((a,b)=>b.length-a.length)[0]);
    const matched=best.length>0&&best.every(Boolean);
    const direct=matched?keys.filter(key=>best.every(arm=>arm.includes(key))):[];
    assert.deepEqual(actual[id],{matched,specificity:direct.length,matched_keys:matched?keys:[],direct_keys:direct,values:selected});
  }
}
module.exports=function({graph,index,options,version},read){
  const data=fast.checked(read('advanced_fast.json',version.advanced_fast_sha256),version);
  const bindings=fast.checked(read('advanced_bindings.json',version.advanced_bindings_sha256),version);
  for(const field of ['source_file_sha256','clinical_content_sha256','clinical_classification_content_sha256','graph_content_sha256']){
    assert.throws(()=>fast.checked({...data,[field]:'stale'},version));
  }
  const t=performance.now();
  const restored=fast.options(bindings,options.registry);
  console.log('Reconstruct Studies classifications (ms)',Math.round(performance.now()-t));
  checkBindings(options.classifications,restored.classifications);
  const view=read('treatment_map_default.json',version.default_snapshot_sha256);
  const comparisons=[...view.comparisons,...view.network_direct_evidence];
  for(const selections of [{},{stage:'iii'},{stage:'iv',subtype:'mucosal'},{setting:'unresectable_metastatic',braf:'mutated',advanced_line:'first_line'},{subtype:'removed',stage:'iv'}]){
    const selected=engine.normalizeSelections(selections),start=performance.now();
    const actual=fast.mapEvidence(data,selected,true);
    const network=fast.networkMatches(data,comparisons,selected);
    const after=performance.now();
    const matches=engine.filterBrowseMatches(index.base,selected,options);
    const facets=engine.browseFacets(index.base,selected,options);
    const full=performance.now();
    console.log(selections,'reports',actual.summary.report_count,'fast map+network (ms)',Math.round(after-start),'original map only (ms)',Math.round(full-after));
    assert.deepEqual(actual.summary,engine.browseSummary(matches,options));
    assert.deepEqual(actual.nodeIds,studies.matchingNodes(index,matches));
    assert.deepEqual(actual.facets,facets);
    checkNetwork(comparisons,options,selected,network);
    checkNetwork([...graph.comparisons,...graph.network_direct_evidence],options,selected,network);
  }
  console.log('All source checks and map parity checks passed.');
};
