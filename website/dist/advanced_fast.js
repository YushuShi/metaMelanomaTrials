/* Read-only projections of AdvancedFilters. The saved release manifest binds
 * these tables to the same clinical sources and map as the detailed views. */
(function(root, factory) {
  if(typeof module==='object'&&module.exports)module.exports=factory(require('./advanced_filters.js'));
  else root.AdvancedFast=factory(root.AdvancedFilters);
})(globalThis,function(engine){
  'use strict';
  const defs=engine.definitions;
  const vocabulary=defs.map(({key,choices})=>[key,...choices.map(choice=>choice.value)]);
  const bits=defs.flatMap(({key},i)=>defs[i].choices.map(({value})=>({key,value})));
  if(bits.length>30)throw new Error('Rebuild the advanced filter bit layout.');
  const versions=['source_file_sha256','clinical_content_sha256','clinical_classification_content_sha256','graph_content_sha256'];
  function checked(data,version){
    if(data?.schema_version!==1||!versions.every(key=>version?.[key]&&data[key]===version[key])||
       JSON.stringify(data.vocabulary)!==JSON.stringify(vocabulary))
      throw new Error('These filter counts belong to another data release.');
    return data;
  }
  // The Studies worker reuses the existing source, scope, evidence and
  // comparison checks. Interning common fields changes no eligibility rules.
  function options(data,registry){
    if(data.record_kind!=='advanced_bindings'||!registry)throw new Error('Study classification bindings unavailable.');
    const fields=data.fields.map(([status,categories,ids,inherited_from,reason])=>({
      status,categories,evidence_ids:ids.map(id=>data.evidence[id]),inherited_from,reason
    }));
    const profiles=Object.create(null);
    for(const [id,independence,cross_setting_comparison,arms,keys] of data.profiles){
      profiles[id]={independence:data.identities[independence],cross_setting_comparison,
        arm_settings:Object.fromEntries(arms.map(([arm,index])=>[arm,fields[index]])),
        fields:Object.fromEntries(defs.map(({key},i)=>[key,fields[keys[i]]]))};
    }
    function unpack(rows,samples){
      const table=Object.create(null);
      for(const [review,suffix,profile,population,arm,sample] of rows){
        const source=data.reviews[review],prefix='CE-'+source.review_binding_sha256.slice(0,24)+'-',id=prefix+suffix;
        const record={...source,profile_id:data.profiles[profile][0],population_id:prefix+population,raw_population_id:population};
        if(samples)Object.assign(record,{sample_record_id:id,raw_sample_id:sample,arm_id:arm==='NA'?null:prefix+arm,raw_arm_id:arm});
        else record.result_id=id;
        table[id]=record;
      }
      return table;
    }
    const {source_file_sha256,clinical_content_sha256,classification_version}=data;
    const classifications={schema_version:1,source_file_sha256,clinical_content_sha256,classification_version,
      content_sha256:data.clinical_classification_content_sha256,profiles,results:unpack(data.results,false),samples:unpack(data.samples,true)};
    return {classifications,registry,clinical_content_sha256,source_file_sha256};
  }
  // Map rows are grouped within a single PMID by identical supported choices.
  // Unsupported restored selections use a bit no row can match.
  function bit(key,value){
    if(value==='all')return 0;
    const i=bits.findIndex(item=>item.key===key&&item.value===value);
    return 1<<(i<0?30:i);
  }
  function mask(selected){
    return defs.reduce((m,{key})=>m|bit(key,selected[key]),0);
  }
  function mapEvidence(data,selections,expanded){
    if(data.record_kind!=='advanced_fast')throw new Error('Map filter data unavailable.');
    const selected=engine.normalizeSelections(selections),all=mask(selected),nodeIds=new Set(),counts=new Map();
    function summarize(wanted){
      if(counts.has(wanted))return counts.get(wanted);
      let report_count=0,result_count=0,sample_count=0;
      for(const groups of data.reports){
        let found=false;
        for(const [supported,results,samples,nodes] of groups){
          if((supported&wanted)!==wanted)continue;
          found=true;result_count+=results;sample_count+=samples;
          if(wanted===all)for(const id of nodes)nodeIds.add(data.nodes[id]);
        }
        if(found)report_count++;
      }
      const summary={...engine.browseSummary([]),report_count,result_count,sample_count};
      counts.set(wanted,summary);return summary;
    }
    const summary=summarize(all);
    const facets=expanded?defs.map(({key,label,choices:values})=>{
      const value=selected[key],active=value!=='all',base=mask({...selected,[key]:'all'});
      const choices=values.map(choice=>{
        const summary=summarize(base|bit(key,choice.value)),count=summary.report_count,available=count>0;
        return {...choice,count,count_unit:'reports',available,eligible:available,selected:value===choice.value,summary};
      });
      if(active&&!choices.some(item=>item.selected))
        choices.push({value,label:value,count:0,count_unit:'reports',available:false,eligible:false,selected:true,unrecognized:true});
      const summary=summarize(base),empty=active&&!choices.some(item=>item.selected&&item.available);
      return {key,label,count_unit:'reports',active,visible:active||choices.some(item=>item.available),value,empty,insufficient:false,
        options:[{value:'all',label:'All',selected:!active,count:summary.report_count,count_unit:'reports',available:true,eligible:true},
          ...choices.filter(item=>item.selected||item.available)],choices,summary,message:empty?'No matching reports.':null};
    }):[];
    return {summary,facets,nodeIds};
  }
  function networkMatches(data,comparisons,selections){
    const selected=engine.normalizeSelections(selections),wanted=mask(selected),matches={};
    const keys=defs.map(d=>d.key).filter(key=>selected[key]!=='all');
    for(const {id} of comparisons){
      const groups=data.network[id];
      if(!Array.isArray(groups))throw new Error('Missing network filter bindings.');
      // Preserve the first most specific qualifying row per arm, then
      // intersect directly supported fields across all randomized arms.
      const best=groups.map(bindings=>{
        let found=null;
        for(const [supported,direct] of bindings){
          if((supported&wanted)!==wanted)continue;
          const current=keys.filter(key=>direct&(1<<defs.findIndex(item=>item.key===key)));
          if(!found||current.length>found.length)found=current;
        }
        return found;
      });
      const matched=best.length>0&&best.every(Boolean);
      const direct=matched?keys.filter(key=>best.every(arm=>arm.includes(key))):[];
      matches[id]={matched,specificity:direct.length,matched_keys:matched?keys:[],direct_keys:direct,values:selections};
    }
    return matches;
  }
  return Object.freeze({checked,options,mapEvidence,networkMatches,vocabulary,bits});
});
