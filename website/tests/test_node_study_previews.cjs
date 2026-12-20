'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const Nodes=require('../dist/treatment_node_studies.js');
const Charts=require('../dist/app.js');
const {buildNode}=require('../scripts/node_study_previews.cjs');

const node={id:'agent:test',label:'Test arm'};
const graph={content_sha256:'a'.repeat(64),metadata:{source_file_sha256:'b'.repeat(64)}};
function fixture(){
  const scope={pmid:'12',report_id:'report12',source_input_sha256:'c'.repeat(64),review_binding_sha256:'d'.repeat(64)};
  const number=value=>({status:'reported',value,raw_text:String(value),unit:'ratio'});
  const result=(result_id,family)=>({...scope,result_id,comparison_id:'comparison',main_result_eligible:true,endpoint:{family},
    measure:'HR',estimate:number(.75),ci_lower:number(.6),ci_upper:number(1.01),confidence_level:{...number(95),unit:'%'}});
  const study={pmid:'12',report_id:scope.report_id,title:'Example report',year:2020,default_visible:true,quantitative_only:true,
    comparisons:[{comparison_id:'comparison',kind:'treatment_comparison',comparator_label:'Comparator',intervention_label:node.label,result_ids:['os','pfs','other-arm']}],
    details:{quantitative_results:[result('os','overall_survival'),result('pfs','progression_free_survival'),result('other-arm','recurrence')],
      quantitative_extraction:[{stage:'R2',task_id:'example-task',record:{pmid:scope.pmid,report_id:scope.report_id,source_sha256:scope.source_input_sha256,
        stage:'R2',study:{study_type:'randomized_trial'},validation:{decision_valid:true,source_sha256:scope.source_input_sha256}}}]}};
  const member=(id,study_id)=>({id,pmid:'12',node_id:node.id,study_id,independent_cohort_count_eligible:true,
    source_bindings:[{...scope,task_id:'example-task',stage:'R2',arm_ids:['A'],result_ids:[id]}]});
  const memberships=[member('os','cohort-1'),member('pfs','cohort-2'),
    {id:'followup',pmid:'13',node_id:node.id,study_id:'cohort-1',independent_cohort_count_eligible:true,title:'=Follow-up',sample_n:25}];
  const preview=buildNode(node,graph.content_sha256,[study],memberships,{});
  return {study,memberships,preview:JSON.parse(JSON.stringify(preview))};
}

test('prepared node views retain endpoint-specific counts, trial design, missing N and CSV cells',()=>{
  const {study,memberships,preview}=fixture();
  assert.deepEqual(preview.views.map(v=>v.endpoint),['','overall_survival','progression_free_survival']);
  for(const {endpoint} of preview.views){
    const live=Nodes.matches([study],memberships,node,Charts,{endpoint});
    const prepared=Nodes.preparedRows(preview,endpoint);
    assert.deepEqual(prepared.map(m=>m.related_report_count),live.map(m=>m.related_report_count));
    assert.deepEqual(Nodes.independentStudyIds(prepared),Nodes.independentStudyIds(live));
    assert.deepEqual(prepared.map(m=>m.prepared_is_trial),live.map(m=>Charts.studyDesignInfo(m.study).is_trial));
    assert.equal(Charts.studyTableCSV(prepared,{include_missing_n:true}),Charts.studyTableCSV(live,{include_missing_n:true}));
  }
  assert.deepEqual(Nodes.preparedRows(preview).map(m=>m.prepared_is_trial),[true,false]);
  assert.deepEqual([...Nodes.independentStudyIds(Nodes.preparedRows(preview,'overall_survival'))],['cohort-1']);
  assert.equal(Nodes.preparedRows(preview,'overall_survival')[0].related_report_count,1);
  assert.equal(Nodes.preparedRows(preview)[0].related_report_count,2);
});
test('preview lookup checks both hashes, source, graph and node before accepting a view',async()=>{
  const {preview}=fixture(),indexHash='1'.repeat(64),chunkHash='2'.repeat(64);
  const expected='./data/node_study_previews/';
  let requests=0;
  async function fetchJson(url,digest){
    requests++;
    if(url===expected+'index.json'){
      assert.equal(digest,indexHash);
      return {schema:1,graph:graph.content_sha256,source:graph.metadata.source_file_sha256,nodes:{[node.id]:{file:'node_0023.json',sha256:chunkHash}}};
    }
    assert.equal(url,expected+'node_0023.json');
    assert.equal(digest,chunkHash);
    return preview;
  }
  assert.equal(await Nodes.loadPreview(node,graph,fetchJson,null),null);
  assert.equal(requests,0);
  assert.equal(await Nodes.loadPreview(node,graph,fetchJson,indexHash),preview);
  assert.equal(requests,2);
  assert.equal(await Nodes.loadPreview(node,{...graph,content_sha256:'outdated'},fetchJson,indexHash),null);
  assert.equal(await Nodes.loadPreview(node,{...graph,metadata:{source_file_sha256:'other'}},fetchJson,indexHash),null);
  assert.equal(requests,2);
  assert.equal(await Nodes.loadPreview(node,graph,async()=>({...preview,node:'another-node'}),indexHash),null);
  assert.equal(await Nodes.loadPreview(node,graph,async()=>{throw Error('bad digest')},indexHash),null);
});

test('a prepared node permits endpoint changes, Trial Only and CSV without source data',()=>{
  const {preview}=fixture(),elements=[];
  const doc={createElement(tag){
    const el={tag,dataset:{},classList:{add(){}},ownerDocument:doc,appendChild(){},replaceChildren(){},
      setAttribute(k,v){this[k]=v;},addEventListener(event,fn){this[event]=fn;}};
    elements.push(el);
    return el;
  }};
  const root=doc.createElement('div');
  let visible,download;
  const api={...Charts,studyDesignInfo(){throw new Error('Source study unavailable');},studyResults(){throw new Error('Source study unavailable');}};
  const mounted=Nodes.mount(root,{node,api,prepared:preview,renderRows:rows=>{visible=rows;return 'ok';},download:csv=>{download=csv;}});
  const selector=elements.find(el=>el.tag==='select'),trial=elements.find(el=>el.textContent==='Trial Only');
  const csv=elements.find(el=>el.textContent==='Download CSV');
  assert.equal(visible.length,2);
  trial.click();
  assert.equal(visible.length,1);
  selector.value='overall_survival';selector.change();
  assert.deepEqual([...Nodes.independentStudyIds(visible)],['cohort-1']);
  csv.click();
  assert.match(download,/OS · HR/);
  assert.doesNotMatch(download,/PFS|Follow-up/);
  trial.click();selector.value='';selector.change();csv.click();
  assert.match(download,/PFS · HR/);
  assert.match(download,/'=Follow-up/);
  mounted.destroy();
});
