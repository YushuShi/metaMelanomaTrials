'use strict';
// node --max-old-space-size=6144 website/scripts/node_study_previews.cjs [project-root]
// Compile one exact treatment at a time. No saved clinical data are modified.
const fs=require('node:fs'),path=require('node:path'),zlib=require('node:zlib');
const {createHash}=require('node:crypto');
const Charts=require('../dist/app.js');
const Nodes=require('../dist/treatment_node_studies.js');
const Quantitative=require('../dist/quantitative_extraction.js');
const Regimens=require('../dist/regimen_definitions.js');
const Source=require('../dist/study_source_projection.js');
const Resolver=require('../dist/treatment_resolver.js');
const digest=bytes=>createHash('sha256').update(bytes).digest('hex');
const pick=(object,keys)=>Object.fromEntries(keys.map(key=>[key,object[key]]));

function prepare(snapshot,normalizations,graph){
  if(snapshot.mode!=='pilot'||normalizations.source_file_sha256!==graph.metadata.source_file_sha256||
     normalizations.content_sha256!==graph.metadata.normalization_content_sha256||
     snapshot.clinical_evidence.content_sha256!==graph.metadata.clinical_content_sha256)
    throw new Error('Treatment map, normalization and clinical sources must be from the same published snapshot.');
  const merged=Quantitative.merge([],{},snapshot);
  const prepared=Regimens.prepareStudies(merged.studies,{normalizations,clinical_content_sha256:snapshot.clinical_evidence.content_sha256});
  const {studies,evidence_registry:registry}=Source.apply(prepared,merged.evidence_registry,snapshot);
  // Match refreshTreatmentLabels, including unambiguous opaque reported-arm IDs.
  const labels=new Map(Resolver.registry.products.map(p=>[p.id,p.label])),reported=new Map();
  for(const study of studies)for(const co of Charts.studyComparisons(study,{registry})){
    const ids=Charts.additionalInterestIds(co),label=Charts.quantitativeText(co.additional_intervention_label);
    if(ids.length===1&&ids[0].startsWith('reported-arm-')&&label){
      if(!reported.has(ids[0]))reported.set(ids[0],new Set());
      reported.get(ids[0]).add(label);
    }
  }
  for(const [id,names] of reported)if(!labels.has(id)&&names.size===1)labels.set(id,[...names][0]);
  return {studies,registry,labels};
}
function reportFields(study,registry){
  const design=Charts.studyDesignInfo(study);
  return {
    study:pick(study,['report_id','pmid','doi','title','year','first_author_surname','author_display','quantitative_only']),
    prepared_trial:pick(Charts.studyTrialIdentifiers(study,{registry}),['trial_label','nct_label']),
    prepared_design:design.is_non_trial,prepared_is_trial:design.is_trial,
    prepared_status:Charts.articleStatusLabel(study),prepared_abstract:Charts.abstractOnly(study)
  };
}
function contrastFields(match,c,registry){
  const display=Charts.studyTablePresentation({...match,...c},{registry,phase_partition:c.phase_partition,presentation_cutoff:c.presentation_cutoff});
  return {
    ...pick(c,['comparator_label','intervention_label','is_add_on','comparator_n','intervention_n','paired_arm_context','total_n','exact_membership_fallback']),
    prepared_arms:[Charts.armTag(c.comparator_label,false,c.comparator_definition),Charts.armTag(c.intervention_label,!!c.is_add_on,c.intervention_definition)],
    prepared_view:{group:display.group,
      samples:display.samples.map(s=>pick(s,['label','sample_size','breakdown','denominator_note'])),
      effects:display.effects.map(e=>pick(e,['label','value','review_needed']))}
  };
}

function buildNode(node,graphHash,studies,memberships,options,check){
  const output={schema:1,node:node.id,graph:graphHash,reports:[],contrasts:[],views:[]};
  const reportIndex=new Map(),contrastIndex=new Map();
  const all=Nodes.matches(studies,memberships,node,Charts,options);
  function addView(endpoint,rows){
    const compact=rows.map(match=>{
      const pmid=String(match.study.pmid);
      if(!reportIndex.has(pmid))reportIndex.set(pmid,output.reports.push(reportFields(match.study,options.registry))-1);
      return {report:reportIndex.get(pmid),independent:[...Nodes.independentStudyIds([match])],related:match.related_report_count,
        contrasts:match.presentation_rows.map(c=>{
          const data=contrastFields(match,c,options.registry),key=JSON.stringify(data);
          if(!contrastIndex.has(key))contrastIndex.set(key,output.contrasts.push(data)-1);
          return contrastIndex.get(key);
        })};
    });
    output.views.push({endpoint,rows:compact});
    if(check)check(rows,Nodes.preparedRows(output,endpoint),endpoint);
  }
  addView('',all);
  for(const endpoint of Nodes.endpoints(all,Charts)){
    // Do not filter the already consolidated display. An endpoint can change
    // the source-bound cohort counts, arm labels and the displayed results.
    const ids=new Set(all.filter(m=>m.results.some(r=>Charts.resultMatches(r,{endpoint}))).map(m=>String(m.study.pmid)));
    const eligible=m=>ids.has(String(m.pmid));
    addView(endpoint,Nodes.matches(studies.filter(eligible),memberships.filter(eligible),node,Charts,{...options,endpoint}));
  }
  return output;
}

function build(root){
  const dir=path.join(root,'website/dist/data'),out=path.join(dir,'node_study_previews');
  function read(name){
    const file=path.join(dir,name+'.json');
    return JSON.parse(fs.existsSync(file)?fs.readFileSync(file):zlib.gunzipSync(fs.readFileSync(file+'.gz')));
  }
  function write(file,value){
    const bytes=JSON.stringify(value)+'\n',dest=path.join(out,file),tmp=dest+'.tmp-'+process.pid;
    fs.writeFileSync(tmp,bytes);fs.renameSync(tmp,dest);
    return {file,sha256:digest(bytes)};
  }
  const graph=read('treatment_map');
  const {studies,registry,labels}=prepare(Quantitative.readSnapshot(read('quantitative_extraction'),dir),read('treatment_normalizations'),graph);
  const index={schema:1,graph:graph.content_sha256,source:graph.metadata.source_file_sha256,nodes:{}};
  const byNode=new Map(graph.nodes.map(node=>[node.id,[]]));
  for(const m of graph.study_memberships)byNode.get(m.node_id).push(m);
  fs.mkdirSync(out,{recursive:true});
  const jobs=graph.nodes.map((node,i)=>({node,i,members:byNode.get(node.id)})).sort((a,b)=>b.members.length-a.members.length);
  let reports=0,views=0,complete=0;
  for(const {node,i,members} of jobs){
    const pmids=new Set(members.map(m=>String(m.pmid)));
    const relevant=m=>pmids.has(String(m.pmid));
    const data=buildNode(node,index.graph,studies.filter(relevant),members,{registry,labels,regimenMemberships:graph.study_memberships.filter(relevant)});
    index.nodes[node.id]=write('node_'+String(i).padStart(4,'0')+'.json',data);
    reports+=data.reports.length;views+=data.views.length;complete++;
    if(complete<=5||complete%50===0)console.error(complete+'/'+jobs.length,node.id,reports+' node-report pairs',views+' views',Math.round(process.memoryUsage().rss/1048576)+' MiB');
  }
  const producers=Object.keys(require.cache).filter(f=>f===__filename||f.startsWith(path.join(root,'website/dist')+path.sep)).map(f=>path.relative(root,f));
  const hash=write('index.json',index).sha256;
  return {hashes:{node_study_previews_sha256:hash},producers,reports,views,nodes:complete};
}
module.exports={build,buildNode,prepare};
if(require.main===module)process.stdout.write(JSON.stringify(build(path.resolve(process.argv[2]||path.join(__dirname,'../..'))))+'\n');
