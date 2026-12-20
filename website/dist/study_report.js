/* Read a single report from the current verified publication. */
(function (root, factory) {
  if(typeof module==='object' && module.exports) module.exports=factory(require('./clinical_evidence.js'),require('./regimen_definitions.js'),require('./study_source_projection.js'));
  else root.StudyReport=factory(root.ClinicalEvidence,root.RegimenDefinitions,root.StudySourceProjection);
})(globalThis,function(clinical,regimens,projection){
  'use strict';
  let indexRequest;
  async function get(id,source,read){
    if(!indexRequest || indexRequest.source!==source){
      indexRequest={source,promise:Promise.all([read('./data/study_detail_index.json'),read('./data/quantitative_extraction.json',source)])};
    }
    let index,m;
    try{[index,m]=await indexRequest.promise;}catch(e){indexRequest=null;throw e;}
    if(index.source!==source||!m.quantitative_parts||!m.publication_ready)throw Error('Stale report index');
    const address=index.reports[id];if(!address)throw Error('Report unavailable');
    const [pmid,q,c,refs]=address;
    async function readPart(i){
      const part=m.quantitative_parts[i];
      if(!part||!/^quantitative_part_\d{4}_[a-f0-9]{16}\.json$/.test(part.file)||!/^[a-f0-9]{64}$/.test(part.sha256))
        throw Error('Invalid report part');
      return read('./data/'+part.file,part.sha256);
    }
    const article=(await readPart(q)).articles.find(a=>a.pmid===pmid);
    const current=(await readPart(c)).clinical.find(a=>a.pmid===pmid);
    if(!article||!current||current.report_id!==id||article.records.at(-1).record.decision.status!==current.current_screening_status||
        !article.records.every(w=>w.record.report_id===id&&w.record.pmid===pmid))throw Error('Report binding differs');
    const evidence=Object.create(null),needed=new Set();
    for(const row of [...current.quantitative_results,...current.sample_size_records]){
      for(const key of row.evidence_ids||[])needed.add(key);
      for(const n of row.reported_numbers||[])for(const key of n.evidence_ids||[])needed.add(key);
    }
    for(const i of refs){
      const part=await readPart(i);
      for(const [key,r] of Object.entries(part.evidence))if(r.source_id.startsWith(id+':')||needed.has(key))evidence[key]=r;
    }
    const payload={...m,articles:[article],clinical_evidence:{...m.clinical_evidence,articles:[current],evidence_registry:evidence}};
    const data=clinical.merge([],{},payload.clinical_evidence);
    const study=data.studies[0];
    study.quantitative_only=m.mode==='pilot';
    study.details={...study.details,quantitative_extraction:article.records,
       fulltext_assessment:m.fulltext_assessment?.reports.find(r=>r.pmid===pmid)||null,
       outcome_display_reconciliation:m.fulltext_assessment?.display_reconciliation.filter(a=>a.pmid===pmid)||[]};
    const ready=projection.apply(regimens.prepareStudies([study]),data.evidence_registry,payload);
    return {study:ready.studies[0],registry:ready.evidence_registry};
  }
  return Object.freeze({get});
});
