/* Read-only treatment picker projection. Full study records remain authoritative
 * for cohort refinements, reversing eligible effects and row presentation. */
(function(root,factory){
  if(typeof module==='object'&&module.exports)module.exports=factory(require('./app.js'),require('./study_indirect.js'),require('./treatment_groups.js'));
  else root.StudySelector=factory(root.MetaSampleSizeCharts,root.StudyIndirect,root.TreatmentGroups);
})(globalThis,function(charts,indirect,groups){
  'use strict';
  const exact='exact-regimen:',category='treatment-class:';
  function picker(source){
    const d=groups.describe(source);
    const {label,key,kind,agent_ids,class_ids,agent_id,known,placebo,single_arm_trial,unspecified_other_treatments}=d;
    return {description:{label,key,kind,agent_ids,class_ids,agent_id,known,placebo,single_arm_trial,unspecified_other_treatments},
      memberships:groups.memberships(d),search_text:groups.searchText(source)};
  }
  function pack(comparison,labels){
    function arm(role,presentation){
      const {key:value,label,definition,placebo}=presentation;
      return {value,label,placebo,complete:charts.completeArmKey(comparison,role),picker:picker(definition)};
    }
    const ids=charts.additionalInterestIds(comparison);
    return {comparison_id:comparison.comparison_id,
      comparator:arm('comparator',charts.comparatorPresentation(comparison)),
      intervention:arm('intervention',charts.interventionPresentation(comparison,labels)),
      additional:ids,additional_keys:ids.map(id=>charts.additionalPresentation(id,labels).key)};
  }
  function sideMatches(arm,selected,extra){
    if(!selected)return true;
    if(selected.startsWith(exact))return arm.complete===selected.slice(exact.length);
    if(!extra&&!arm.value)return false;
    if(selected.startsWith(category))return arm.picker.memberships.includes(selected.slice(category.length));
    if(arm.value===selected)return true;
    return !!extra&&!selected.startsWith('intervention:')&&(extra.additional.includes(selected)||extra.additional_keys.includes(selected));
  }
  function matches(row,comparator,intervention){
    return sideMatches(row.comparator,comparator)&&sideMatches(row.intervention,intervention,row);
  }
  function browsePair(rows,comparator,intervention,catalog){
    if([comparator,intervention].some(value=>!value||value.startsWith(category)&&!value.startsWith(category+'agent:')))return null;
    let pair=null;
    for(const row of rows){
      if(!matches(row,comparator,intervention))continue;
      const keys=[row.comparator.complete,row.intervention.complete];
      if(keys.some((key,i)=>!key||pair&&pair[i]!==key))return null;
      pair=keys;
    }
    const ids=pair?.map(key=>catalog.ids.get(key));
    return ids?.every(Boolean)?ids:null;
  }
  const caches=new WeakMap();
  function tree(role,options,catalog){
    let cache=caches.get(catalog);
    if(!cache){
      const choices=catalog.choices.map(row=>({...row,picker:picker(row.definition||row.label)}));
      cache={catalog:{...catalog,choices},trees:new Map()};
      caches.set(catalog,cache);
    }
    const key=role+JSON.stringify(options);
    if(cache.trees.has(key))return cache.trees.get(key);
    const value=indirect.pickerTree(options,cache.catalog,groups,role);
    if(cache.trees.size>=16)cache.trees.delete(cache.trees.keys().next().value);
    cache.trees.set(key,value);
    return value;
  }
  function choices(rows,selection,changed,catalog){
    const next={comparator:selection.comparator||'',intervention:selection.intervention||''};
    function clear(role){
      if(next[role]&&!next[role].startsWith(exact)&&!rows.some(row=>matches(row,next.comparator,next.intervention)))next[role]='';
    }
    clear(changed==='intervention'?'comparator':'intervention');clear('comparator');clear('intervention');
    const raw=[selection.raw?.comparator,selection.raw?.intervention];
    const pair=raw.every(id=>catalog.labels.has(id))?raw:browsePair(rows,next.comparator,next.intervention,catalog);
    // Preserve first occurrence order and last representative, as in the
    // original Maps. The comparator caption is chosen over the full scope.
    const labels=new Map(),comparators=new Map(),interventions=new Map();
    let legacy=null;
    for(const row of rows){
      const {comparator:c,intervention:i}=row;
      const old=labels.get(c.value);
      if(!old||c.placebo&&!old.placebo||c.placebo===old.placebo&&c.label.localeCompare(old.label)<0)labels.set(c.value,c);
      if(c.value&&sideMatches(i,next.intervention,row))comparators.set(c.value,c);
      if(i.value&&sideMatches(c,next.comparator))interventions.set(i.value,i);
      if(!legacy&&row.additional.includes(next.intervention))legacy=i.value;
    }
    function options(table,labels){
      return Array.from(table.values(),({value,label,picker})=>({value,label:labels?.get(value)?.label||label,picker}));
    }
    const selectors={comparator:tree('comparator',options(comparators,labels),catalog),
      intervention:tree('intervention',options(interventions),catalog)};
    if(legacy&&next.intervention&&!next.intervention.startsWith(category)&&!next.intervention.startsWith('intervention:')&&!next.intervention.startsWith(exact))next.intervention=legacy;
    return {...next,selectors,pair};
  }
  return Object.freeze({pack,matches,choices});
});
