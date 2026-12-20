#!/usr/bin/env node
/* Build with node --max-old-space-size=6144 website/scripts/advanced_fast.cjs [release root].
 * Use --verify to compare the saved projection against the full-source engine
 * without writing files. No retrieval, review or estimate generation occurs. */
'use strict';
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict'),zlib=require('node:zlib');
const engine=require('../dist/advanced_filters.js'),fast=require('../dist/advanced_fast.js');
const nodeStudies=require('../dist/treatment_node_studies.js'),map=require('../dist/treatment_map.js');
const root=require.main===module&&process.argv.slice(2).find(value=>!value.startsWith('--'));
const directory=path.resolve(root||path.join(__dirname,'../..'),'website/dist/data');
const digest=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
function read(file,hash){
  const target=path.join(directory,file);
  const bytes=fs.existsSync(target)?fs.readFileSync(target):zlib.gunzipSync(fs.readFileSync(target+'.gz'));
  if(hash)assert.equal(digest(bytes),hash,'Unexpected content in '+file);
  return JSON.parse(bytes);
}
function intern(){
  const keys=new Map(),values=[];
  function index(value){
    const key=JSON.stringify(value);
    if(!keys.has(key)){keys.set(key,values.length);values.push(value);}
    return keys.get(key);
  }
  return {values,index};
}
// Retain all decision fields and source IDs. The source dataset continues to
// supply quotes, labels and verbose review notes used in the detail drawer.
function pack(source,header){
  const fields=intern(),identities=intern(),reviews=intern(),evidence=intern();
  function field({status,categories,evidence_ids,inherited_from,reason}){
    return fields.index([status,categories,evidence_ids.map(evidence.index),inherited_from,reason]);
  }
  const indices=new Map(),profiles=[];
  for(const [id,profile] of Object.entries(source.profiles)){
    indices.set(id,profiles.length);
    profiles.push([id,identities.index(profile.independence),profile.cross_setting_comparison,
      Object.entries(profile.arm_settings).map(([arm,row])=>[arm,field(row)]),
      engine.definitions.map(({key})=>field(profile.fields[key]))]);
  }
  function rows(records,samples){
    return Object.entries(records).map(([id,row])=>{
      const {pmid,report_id,source_input_sha256,review_binding_sha256,review_stage,raw_population_id,raw_arm_id}=row;
      const prefix='CE-'+review_binding_sha256.slice(0,24)+'-';
      assert.equal(row[samples?'sample_record_id':'result_id'],id);
      assert(id.startsWith(prefix)&&indices.has(row.profile_id));
      assert.equal(row.population_id,prefix+raw_population_id);
      const review=reviews.index({pmid,report_id,source_input_sha256,review_binding_sha256,review_stage});
      const record=[review,id.slice(prefix.length),indices.get(row.profile_id),raw_population_id];
      if(samples){
        assert.equal(row.arm_id,raw_arm_id==='NA'?null:prefix+raw_arm_id);
        record.push(raw_arm_id,row.raw_sample_id);
      }
      return record;
    });
  }
  return {...header,record_kind:'advanced_bindings',classification_version:source.classification_version,profiles,
    fields:fields.values,evidence:evidence.values,identities:identities.values,reviews:reviews.values,
    results:rows(source.results,false),samples:rows(source.samples,true)};
}
function mapTable(index,graph,options,header){
  const nodes=intern();
  function support(row,sample){
    // The fast map table covers individual source results and counts. A
    // synthesized contrast has distinct OR groups that cannot share one mask.
    assert(!(row.review_stage==='Full-text review'&&Array.isArray(row.source_filter_bindings)),
      'Grouped follow-up bindings require a new projection version.');
    const entry=sample?engine.sampleClassification(row,options):engine.resultClassification(row,options);
    const matches=sample?engine.classifiedSampleMatches:engine.resultMatches;
    let flags=0;
    fast.bits.forEach(({key,value},i)=>{
      if(entry?.fields?.[key]?.status==='supported'&&matches(row,{[key]:value},options))flags|=1<<i;
    });
    return flags;
  }
  const reports=index.base.map(match=>{
    const groups=new Map();
    function add(row,sample){
      const flags=support(row,sample);
      if(!groups.has(flags))groups.set(flags,[flags,0,0,new Set()]);
      const group=groups.get(flags);
      group[sample?2:1]++;
      for(const id of index.nodesByRecord.get(row.result_id||row.sample_record_id))group[3].add(nodes.index(id));
    }
    for(const row of match.results)add(row,false);
    for(const sample of match.browse_samples)add(sample,true);
    return [...groups.values()].map(([flags,results,samples,ids])=>[flags,results,samples,[...ids]]);
  });
  const network=Object.create(null);
  for(const {id,analysis} of [...graph.comparisons,...graph.network_direct_evidence]){
    const groups=analysis?.network_arm_filter_bindings||[analysis?.filter_bindings||[]];
    const arms=groups.map(group=>group.map(row=>{
      const fields=engine.resultClassification(row,options)?.fields||{};
      const direct=engine.definitions.reduce((bits,{key},i)=>fields[key]?.status==='supported'&&!fields[key].inherited_from?bits|(1<<i):bits,0);
      return [support(row,false),direct];
    }));
    if(network[id])assert.deepEqual(network[id],arms);
    network[id]=arms;
  }
  return {...header,record_kind:'advanced_fast',nodes:nodes.values,reports,network};
}
// Stream source shards, keeping just the membership and classification keys.
function load(){
  const version=read('treatment_map_version.json');
  const {graph_content_sha256,source_file_sha256,clinical_content_sha256,clinical_classification_content_sha256}=version;
  const header={schema_version:1,graph_content_sha256,source_file_sha256,clinical_content_sha256,clinical_classification_content_sha256,vocabulary:fast.vocabulary};
  const graph=read('treatment_map.json',version.graph_file_sha256);
  const source=read('clinical_classifications.json');
  const manifest=read('quantitative_extraction.json',source_file_sha256);
  assert.equal(source.schema_version,1);
  assert.equal(graph.content_sha256,graph_content_sha256);
  assert.equal(source.content_sha256,clinical_classification_content_sha256);
  assert.equal(manifest.clinical_evidence.content_sha256,clinical_content_sha256);
  for(const obj of [source,graph.metadata]){
    assert.equal(obj.clinical_content_sha256,clinical_content_sha256);
    assert.equal(obj.source_file_sha256,source_file_sha256);
  }
  const registry=Object.create(null),articles=[];
  function row(r){
    const {pmid,report_id,main_result_eligible,review_stage,result_id,sample_record_id,population_id,arm_id,source_input_sha256,review_binding_sha256,scope,source_filter_bindings}=r;
    const {id,arm_id:arm,population_id:population}=r.quantitative_record||{};
    return {pmid,report_id,main_result_eligible,review_stage,result_id,sample_record_id,population_id,arm_id,source_input_sha256,review_binding_sha256,scope,source_filter_bindings,
      quantitative_record:{id,arm_id:arm,population_id:population}};
  }
  for(const {file,sha256} of manifest.quantitative_parts){
    const part=read(file,sha256);
    for(const {pmid,current_main_eligible,publication_hold,quantitative_results,sample_size_records} of part.clinical){
      if(current_main_eligible&&!publication_hold)articles.push({pmid,current_main_eligible,publication_hold,
        quantitative_results:quantitative_results.map(row),sample_size_records:sample_size_records.map(row)});
    }
    for(const [id,anchor] of Object.entries(part.evidence))if(source.evidence_registry[id])registry[id]=anchor;
  }
  const index=nodeStudies.filterIndex(graph,{articles},graph.comparisons,map.neutralControl);
  return {graph,index,options:{classifications:source,registry,clinical_content_sha256,source_file_sha256},header,version};
}
function save(data){
  const file=data.record_kind+'.json',target=path.join(directory,file),bytes=Buffer.from(JSON.stringify(data)+'\n');
  const compressed=!fs.existsSync(target)&&fs.existsSync(target+'.gz');
  const output=compressed?target+'.gz':target;
  fs.writeFileSync(output+'.tmp',compressed?zlib.gzipSync(bytes):bytes);fs.renameSync(output+'.tmp',output);
  console.error(file,bytes.length,'bytes',digest(bytes));
  return digest(bytes);
}
if(require.main===module){
  const context=load(),{graph,index,header,options}=context;
  console.error(index.base.length,'reports,',index.nodesByRecord.size,'source records,',Object.keys(options.registry).length,'classification anchors');
  if(process.argv.includes('--verify'))require('../tests/verify_advanced_fast.cjs')(context,read);
  else {
    const hashes={advanced_bindings_sha256:save(pack(options.classifications,header)),
      advanced_fast_sha256:save(mapTable(index,graph,options,header))};
    process.stdout.write(JSON.stringify({hashes,producers:['website/scripts/advanced_fast.cjs','website/dist/advanced_fast.js']}));
  }
}
module.exports={pack,mapTable,load,read};
