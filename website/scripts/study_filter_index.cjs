#!/usr/bin/env node
/* Build a source-bound, read-only index for the Studies filter worker.
   Usage: node --max-old-space-size=8192 website/scripts/study_filter_index.cjs [release root] */
'use strict';
const fs=require('node:fs'),path=require('node:path'),zlib=require('node:zlib'),crypto=require('node:crypto');
const Charts=require('../dist/app.js'),Cells=require('../dist/study_cells.js'),Quantitative=require('../dist/quantitative_extraction.js');
const {prepare}=require('./study_browse_defaults.cjs');
const Selector=require('../dist/study_selector.js');
const root=path.resolve(process.argv[2]||path.join(__dirname,'../..'));
const dir=path.join(root,'website/dist/data'),out=path.join(dir,'study_filters');
const digest=body=>crypto.createHash('sha256').update(body).digest('hex');
const read=name=>fs.readFileSync(path.join(dir,name+'.json'));
const meta=JSON.parse(read('treatment_map_version')),defaults=JSON.parse(read('study_browse_default'));
if(meta.source_file_sha256!==digest(read('quantitative_extraction'))||defaults.source!==meta.source_file_sha256||defaults.graph!==meta.graph_content_sha256)throw Error('Rebuild Studies first');
fs.mkdirSync(out,{recursive:true});
function save(name,value){
  const bytes=JSON.stringify(value)+'\n',hash=digest(bytes);
  const file=path.join(out,name+'.json.gz'),tmp=file+'.tmp-'+process.pid;
  fs.writeFileSync(tmp,zlib.gzipSync(bytes,{level:3}));fs.renameSync(tmp,file);
  return hash;
}
function source(){
  const snapshot=Quantitative.readSnapshot(JSON.parse(read('quantitative_extraction')),dir);
  const norms=JSON.parse(read('treatment_normalizations'));
  if(norms.content_sha256!==meta.normalization_content_sha256)throw Error('Treatment release changed');
  return prepare(snapshot,norms);
}
const {studies,registry,labels}=source(),selection={evidence_registry:registry,treatment_labels:labels};
const base=Charts.filterStudies(studies,selection);
const ids=new Map(base.map(({study},i)=>[study.report_id,i]));
console.error('Eligible source studies',base.length);
const entries=base.map(({study,comparisons})=>({trial:Charts.studyDesignInfo(study).is_trial,comparisons:comparisons.map(c=>Selector.pack(c,labels))}));
const endpoints={};
// Only result-bearing reports can match an endpoint. Use the same eligibility,
// denominator, direction and presentation functions as the detailed table.
for(const {id:endpoint,enabled} of defaults.endpoints){
  if(!enabled)continue;
  const query={...selection,endpoint,measure:Charts.defaultEffectMeasure(endpoint),include_orr:endpoint==='response',orr_only:endpoint==='response'};
  const candidates=base.filter(m=>m.results.some(r=>Charts.resultMatches(r,query))).map(m=>m.study);
  const matches=Charts.filterStudies(candidates,query);
  const rows=Cells.prepare(Charts.visibleStudyMatches(matches,{registry,labels}),registry);
  const groups=matches.map(m=>{
    const i=ids.get(m.study.report_id);
    const keys=new Set(m.comparisons.map(c=>c.comparison_id));
    const positions=entries[i].comparisons.flatMap((c,j)=>keys.has(c.comparison_id)?[j]:[]);
    if(positions.length!==m.comparisons.length)throw Error('Ambiguous comparison in '+m.study.report_id);
    return [i,positions];
  });
  endpoints[endpoint]={groups,hash:save('endpoint_'+endpoint,rows)};
  console.error(endpoint,matches.length,rows.length);
}
// Group together reports on similar treatments. Only matching shards are
// needed for drug, class, and pair filters. Keep all original study fields.
const byReport=new Map();
for(const [id,item] of Object.entries(registry)){
  const report=item.source_id?.split(':')[0];
  if(!byReport.has(report))byReport.set(report,{});
  byReport.get(report)[id]=item;
}
const parts=[];
let batch=[],size=0;
function flush(){
  if(batch.length)parts.push(save('part_'+parts.length,batch));
  batch=[];size=0;
}
const sorted=base.map(({study,comparisons},i)=>({study,i,key:comparisons.map(c=>Charts.interventionPresentation(c,labels).key).sort().join('|')}));
sorted.sort((a,b)=>a.key.localeCompare(b.key));
for(const {study,i} of sorted){
  const evidence={...byReport.get(study.report_id)};
  // Include cross-source evidence referenced by a report as well.
  const raw=JSON.stringify(study,(k,v)=>{if(typeof v==='string'&&Object.hasOwn(registry,v))evidence[v]=registry[v];return v;});
  if(size>3000000)flush();
  entries[i].part=parts.length;
  batch.push([i,study,evidence]);size+=raw.length+JSON.stringify(evidence).length;
}
flush();
const hash=save('index',{schema:1,source:defaults.source,graph:defaults.graph,labels:[...labels],entries,endpoints,parts});
console.error('Study shards',parts.length,'index bytes',JSON.stringify(entries).length);
process.stdout.write(JSON.stringify({hashes:{study_filter_index_sha256:hash},producers:['website/scripts/study_filter_index.cjs','website/dist/study_cells.js','website/dist/study_selector.js','website/dist/study_filter_worker.js']}));
