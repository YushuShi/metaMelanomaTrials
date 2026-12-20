#!/usr/bin/env node
/* Precompute frequently used single treatment selections, without an endpoint
 * or advanced filter. The live matcher still decides which rows are visible.
 * Usage: node website/scripts/study_treatment_views.cjs [project root] [filter index SHA-256] */
'use strict';
const fs=require('node:fs'),path=require('node:path'),zlib=require('node:zlib'),crypto=require('node:crypto');
const Charts=require('../dist/app.js'),Cells=require('../dist/study_cells.js'),Selector=require('../dist/study_selector.js');
const root=path.resolve(process.argv[2]||path.join(__dirname,'../..'));
const dir=path.join(root,'website/dist/data'),parts=path.join(dir,'study_filters');
const digest=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
function readPart(file,hash){
  const bytes=zlib.gunzipSync(fs.readFileSync(path.join(parts,file+'.json.gz')));
  if(digest(bytes)!==hash)throw Error('Study filter checksum mismatch: '+file);
  return JSON.parse(bytes);
}
function save(file,data,gzip=false){
  const bytes=JSON.stringify(data)+'\n',tmp=file+'.tmp-'+process.pid;
  fs.writeFileSync(tmp,gzip?zlib.gzipSync(bytes,{level:3}):bytes);
  fs.renameSync(tmp,file);
  return digest(bytes);
}

function chooseViews(entries,defaults){
  const keys=new Map(defaults.catalog.keys),ranked=[];
  for(const role of ['comparator','intervention']){
    const options=new Set(defaults.selectors[role].filter(o=>!o.disabled).map(o=>keys.has(o.value)?'exact-regimen:'+keys.get(o.value):o.value));
    const byValue=new Map();
    for(const [id,entry] of entries.entries())for(const c of entry.comparisons){
      const arm=c[role],classes=arm.picker.memberships.map(name=>'treatment-class:'+name);
      if(arm.complete)classes.push('exact-regimen:'+arm.complete);
      for(const value of classes){
        if(!options.has(value))continue;
        const comparator=role==='comparator'?value:'',intervention=role==='intervention'?value:'';
        if(!Selector.matches(c,comparator,intervention))continue;
        if(!byValue.has(value))byValue.set(value,{role,value,comparator,intervention,ids:new Set()});
        byValue.get(value).ids.add(id);
      }
    }
    for(const choice of byValue.values())if(choice.ids.size>100)ranked.push(choice);
  }
  ranked.sort((a,b)=>b.ids.size-a.ids.size||a.value.localeCompare(b.value));
  // Reserve room for exact regimens and both sides of common agent and
  // class selections. Budget by candidate reports before consolidation.
  // The two broad control choices overlap heavily. Reserve a separate slot
  // for each so they do not displace common active treatments.
  const controls=ranked.filter(v=>v.role==='comparator'&&['treatment-class:no-comparator','treatment-class:controls'].includes(v.value));
  const active=ranked.filter(v=>!controls.includes(v));
  const selected=new Set();
  let remaining=9800;
  function take(choice){
    if(selected.has(choice)||selected.size>=20-controls.length||choice.ids.size>remaining)return;
    selected.add(choice);remaining-=choice.ids.size;
  }
  active.filter(v=>v.value.startsWith('exact-regimen:')).forEach(take);
  for(const role of ['intervention','comparator']){
    const choices=active.filter(v=>v.role===role&&v.value.startsWith('treatment-class:'));
    choices.filter(v=>v.value.startsWith('treatment-class:agent:')).slice(0,4).forEach(take);
    choices.filter(v=>!v.value.startsWith('treatment-class:agent:')).slice(0,2).forEach(take);
  }
  active.forEach(take);
  return [...selected,...controls];
}
function build(){
  const version=JSON.parse(fs.readFileSync(path.join(dir,'treatment_map_version.json')));
  const index=readPart('index',process.argv[3]??version.study_filter_index_sha256);
  const defaults=JSON.parse(fs.readFileSync(path.join(dir,'study_browse_default.json')));
  if(index.schema!==1||index.source!==version.source_file_sha256||index.graph!==version.graph_content_sha256||
     defaults.source!==index.source||defaults.graph!==index.graph)throw Error('Rebuild study filters for this publication first.');
  const jobs=chooseViews(index.entries,defaults);
  const views=projectViews(index,jobs);
  return saveViews(index,views);
}
function saveViews(index,views){
  // The picker can offer "No comparator" as a class and as a treatment.
  // Reuse a view only if every scoped arm agrees for these two selections.
  const group='treatment-class:no-comparator',single='__single_arm__',item=views[JSON.stringify([group,''])];
  if(item&&index.entries.every(e=>e.comparisons.every(c=>Selector.matches(c,group,'')===Selector.matches(c,single,''))))
    views[JSON.stringify([single,''])]=item;
  const hash=save(path.join(dir,'study_treatments.json'),{source:index.source,graph:index.graph,views});
  return {hashes:{study_treatments_sha256:hash},producers:['website/scripts/study_treatment_views.cjs']};
}
function projectViews(index,jobs,offset=0){
  const labels=new Map(index.labels);
  const requested=new Set(jobs.flatMap(job=>[...job.ids]));
  const chunks=new Set([...requested].map(i=>index.entries[i].part)),source=new Map();
  // Read each needed shard once, retaining only studies requested by a view.
  for(const part of chunks){
    for(const [id,study,evidence] of readPart('part_'+part,index.parts[part])){
      if(!requested.has(id))continue;
      if(index.entries[id].part!==part||source.has(id))throw Error('Ambiguous study filter record '+id);
      source.set(id,{study,evidence});
    }
  }
  if(source.size!==requested.size)throw Error('Incomplete study filter records');
  const views={};
  for(const [i,{comparator,intervention,ids}] of jobs.entries()){
    const registry=Object.create(null),studies=[];
    for(const id of ids){
      const {study,evidence}=source.get(id);
      studies.push(study);Object.assign(registry,evidence);
    }
    const query={comparator,intervention,trials_only:false,endpoint:'',measure:'',include_orr:false,orr_only:false,
      treatment_labels:labels,evidence_registry:registry};
    const matches=Charts.filterStudies(studies,query);
    const rows=Cells.prepare(Charts.visibleStudyMatches(matches,{registry,labels}),registry);
    const key=JSON.stringify([comparator,intervention]),file='treatment_'+(offset+i);
    const sha256=save(path.join(parts,file+'.json.gz'),rows,true);
    views[key]={file,sha256};
    console.error(file,key,ids.size+' candidates',rows.length+' reports');
  }
  return views;
}
module.exports={chooseViews,projectViews,saveViews};
if(require.main===module)process.stdout.write(JSON.stringify(build())+'\n');
