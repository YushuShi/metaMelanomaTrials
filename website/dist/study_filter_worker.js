/* The display thread receives only finished table cells and menu choices.
   Use the same source-scoped matching and rendering code as the full view. */
'use strict';
importScripts('semantic_numeric_display.js','evidence_display.js','numeric_evidence_release.js','numeric_evidence_display.js',
  'clinical_evidence.js','treatment_registry.js','treatment_resolver.js','treatment_groups.js','regimen_source_rules.js',
  'regimen_definitions.js','melanoma_scope.js','trial_registry.js','trial_identifiers.js','trial_search.js',
  'statistical_math.js','confidence_intervals.js','wald_interval.js','single_arm_denominators.js','quantitative_extraction.js',
  'treatment_source_reviews.js','study_source_projection.js','cohort_alias_rules.js','concise_study_groups.js',
  'outcome_source_rules.js','outcome_reconciliation.js','study_design_display.js','advanced_filters.js','advanced_fast.js',
  'treatment_map_effects.js','treatment_map_analysis.js','treatment_network_model.js','treatment_network_authors.js',
  'treatment_network_evidence.js','study_indirect.js','app.js','study_cells.js','study_selector.js');

const Charts=self.MetaSampleSizeCharts,engine=self.AdvancedFilters;
const parts=new Map(),previousViews=new Map();
let version,catalog,index,labels,clinical,treatments,menus,current,queued,working=false;
const yieldTask=()=>new Promise(resolve=>setTimeout(resolve,0));
function check(ticket){if(ticket!==current)throw Error('Superseded');}
async function read(name,hash){
  if(!/^[a-f0-9]{64}$/.test(hash))throw Error('Missing study data signature');
  const response=await fetch('./data/'+name+'.json',{cache:'no-cache'});
  if(!response.ok)throw Error('Unable to read study data '+name);
  const bytes=await response.arrayBuffer();
  const digest=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
  if(digest!==hash)throw Error('Study data release changed');
  return JSON.parse(new TextDecoder().decode(bytes));
}
async function initialize(){
  if(index)return;
  const data=await read('study_filters/index',version.study_filter_index_sha256);
  if(data.schema!==1||data.source!==version.source_file_sha256||data.graph!==version.graph_content_sha256)
    throw Error('These study filters belong to another publication.');
  index=data;labels=new Map(data.labels);
}
function remember(cache,key,value,limit){
  if(cache.has(key))cache.delete(key);
  cache.set(key,value);
  if(cache.size>limit)cache.delete(cache.keys().next().value);
}
async function source(ids,ticket){
  const selected=new Set(ids),rows=[],registry=Object.create(null);
  const needed=[...new Set(ids.map(i=>index.entries[i].part))];
  const chunks=needed.filter(i=>parts.has(i)).concat(needed.filter(i=>!parts.has(i)));
  for(let n=0;n<chunks.length;n+=4){
    check(ticket);
    await Promise.all(chunks.slice(n,n+4).map(async key=>{
      const chunk=parts.get(key)||await read('study_filters/part_'+key,index.parts[key]);
      remember(parts,key,chunk,20);
      for(const [id,study,anchors] of chunk)if(selected.has(id)){
        rows.push([id,study]);Object.assign(registry,anchors);
      }
    }));
  }
  if(rows.length!==ids.length)throw Error('Study filter input is incomplete.');
  return {studies:rows.sort((a,b)=>a[0]-b[0]).map(r=>r[1]),registry};
}
// Each report belongs to exactly one shard. Counts of distinct reports add
// across disjoint shards, even when one report has many arms or outcomes.
function combine(batches){
  if(batches.length===1)return batches[0];
  const count=items=>items.reduce((n,item)=>n+item.count,0);
  const sum=items=>({report_count:items.reduce((n,item)=>n+item.summary.report_count,0)});
  const facets=batches[0].facets.map((field,k)=>{
    const fields=batches.map(view=>view.facets[k]),summary=sum(fields);
    const choices=field.choices.map((choice,j)=>{
      const n=count(fields.map(f=>f.choices[j]));
      return {...choice,count:n,available:n>0,eligible:n>0,summary:{report_count:n}};
    });
    const empty=field.active&&!choices.some(c=>c.selected&&c.available);
    return {...field,summary,choices,visible:field.active||choices.some(c=>c.available),empty,
      message:empty?'No matching reports.':null,options:[{...field.options[0],count:summary.report_count},...choices.filter(c=>c.available||c.selected)]};
  });
  return {facets,summary:sum(batches),across:batches[0].across,rows:batches.flatMap(b=>b.rows)};
}
async function filter({ticket,selection,changed,expanded}){
  await initialize();check(ticket);
  const {endpoint,trials_only:trial,advanced}=selection;
  const constrained=endpoint?index.endpoints[endpoint]:null;
  if(endpoint&&!constrained)throw Error('Endpoint unavailable');
  const all=constrained?constrained.groups.map(([i,js])=>[i,js.map(j=>index.entries[i].comparisons[j])]):
    index.entries.map((entry,i)=>[i,entry.comparisons]);
  const pool=trial?all.filter(([i])=>index.entries[i].trial):all;
  const choices=StudySelector.choices(pool.flatMap(row=>row[1]),selection,changed,catalog);
  const {comparator,intervention,pair}=choices;
  const query={...selection,comparator,intervention,treatment_labels:labels};
  const active=engine.activeCount(advanced),restricted=!!(comparator||intervention);
  const across=!!pair&&(active||expanded);
  const key=JSON.stringify([endpoint,trial,comparator,intervention,advanced,expanded]);
  if(previousViews.has(key))return {choices,...previousViews.get(key)};
  const reverse=comparator?.startsWith('exact-regimen:')&&intervention?.startsWith('exact-regimen:')&&comparator!==intervention;
  let result,saved;
  if(restricted&&!active&&!expanded&&!endpoint&&version.study_treatments_sha256){
    if(!treatments){
      const data=await read('study_treatments',version.study_treatments_sha256);
      if(data.source!==index.source||data.graph!==index.graph)throw Error('Treatment release changed.');
      treatments=data.views;
    }
    saved=treatments[JSON.stringify([comparator,intervention])];
  }
  if(saved){
    if(!/^treatment_\d+$/.test(saved.file))throw Error('Invalid treatment view');
    const rows=await read('study_filters/'+saved.file,saved.sha256);
    result={rows:trial?rows.filter(r=>r.prepared_is_trial):rows};
  }else if(!restricted&&!active&&!expanded){
    // Base rows and the trial flag are already in the browser.
    const rows=constrained?await read('study_filters/endpoint_'+endpoint,constrained.hash):null;
    result={rows:trial&&rows?rows.filter(row=>row.prepared_is_trial):rows};
  }else{
    if((active||expanded)&&!clinical){
      const data=AdvancedFast.checked(await read('advanced_bindings',version.advanced_bindings_sha256),version);
      clinical=AdvancedFast.options(data,{}).classifications;
    }
    check(ticket);
    // Check candidates before loading the study. Match against ALL original
    // arms: consolidated cohorts and reverse pairs may rely on companion arms.
    let candidates=pool.map(([i])=>i).filter(i=>across||!restricted||index.entries[i].comparisons.some(c=>
      StudySelector.matches(c,comparator,intervention)||reverse&&StudySelector.matches(c,intervention,comparator)));
    // A clinical menu's own dimension is omitted from its counts. With two
    // selections the omitted-dimension menus are the saved single-filter views.
    // Re-evaluate the intersection against source records, including sample-only
    // matches. Never form a clinical intersection by joining visible table rows.
    const heldOut=new Map();
    if(!endpoint&&!restricted&&active>=2&&version.study_facets_sha256){
      menus??=await read('study_facets',version.study_facets_sha256);
      if(menus.source!==index.source||menus.graph!==index.graph)throw Error('Clinical menu release changed.');
      const keys=Object.entries(advanced).filter(([,v])=>v&&v!=='all');
      const sets=keys.map(k=>menus.candidates?.[JSON.stringify(k)]);
      if(sets.every(Array.isArray)){
        if(expanded&&active===2){
          for(const [i,entry] of keys.entries()){
            const view=menus.views[JSON.stringify([trial,...entry])];
            if(!view||!/^clinical_\d+$/.test(view.file))continue;
            const field=keys[1-i][0];
            const saved=await read('study_filters/'+view.file,view.sha256);
            heldOut.set(field,saved.facets.find(f=>f.key===field));
          }
        }
        const required=expanded&&heldOut.size!==active?active-1:active;
        const memberships=sets.map(ids=>new Set(ids));
        candidates=candidates.filter(id=>memberships.filter(set=>set.has(id)).length>=required);
      }
    }
    async function browse({studies,registry},q,facets,table){
      q={...q,clinical_classifications:clinical,clinical_content_sha256:version.clinical_content_sha256,evidence_registry:registry};
      const base=[];
      for(let i=0;i<studies.length;i+=128){
        check(ticket);
        base.push(...Charts.filterStudies(studies.slice(i,i+128),{...q,advanced:undefined}));
        if(i+128<studies.length)await yieldTask();
      }
      const options=Charts.advancedBrowseOptions(q);
      const matches=active?engine.filterBrowseMatches(base,advanced,options).map(Charts.advancedPopulationMatch):base;
      const visible=options.browseMatchesFor(matches);
      const rows=table?StudyCells.prepare(visible,registry):undefined;
      const summary=engine.browseSummary(visible);
      return {rows,summary,facets:facets?engine.browseFacets(base,advanced,options):[]};
    }
    // Bound working memory even for a very broad class or combinations of
    // clinical filters. Retain only the finished display rows between batches.
    const groups=new Map();
    for(const i of candidates){
      const key=index.entries[i].part;
      if(!groups.has(key))groups.set(key,[]);
      groups.get(key).push(i);
    }
    const chunks=[...groups.values()],batches=[];
    for(let start=0;start<Math.max(chunks.length,1);start+=12){
      check(ticket);
      const input=await source(chunks.slice(start,start+12).flat(),ticket);
      let batch=await browse(input,query,expanded&&!across,true);
      if(across){
        check(ticket);
        const network=await browse(input,{...query,comparator:'',intervention:''},expanded,false);
        batch={...network,rows:batch.rows,across:true};
      }
      batches.push(batch);
      if(start+12<chunks.length){
        postMessage({ticket,progress:start+12,total:chunks.length});
        await yieldTask();
      }
    }
    result=combine(batches);
    if(heldOut.size)result.facets=result.facets.map(field=>heldOut.get(field.key)||field);
  }
  remember(previousViews,key,result,5);
  return {choices,...result};
}
self.onmessage=async event=>{
  const message=event.data;
  if(message.version){version=message.version;catalog=message.catalog;return;}
  current=message.ticket;
  queued=message.cancel?null:message;
  if(working)return;
  working=true;
  try{
    while(queued){
      const task=queued,{ticket}=task;queued=null;
      try{
        const result=await filter(task);
        if(ticket===current)postMessage({ticket,...result});
      }catch(error){
        if(ticket===current)postMessage({ticket,error:error.message});
      }
    }
  }finally{working=false;}
};
