'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path'),crypto=require('node:crypto');
const compact=require('../dist/quantitative_extraction.js');
const charts=require('../dist/app.js');

test('staged publication parts hydrate identically in browser and offline loaders',async t=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'melanoma-ui-parts-'));
  t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const pieces=[{articles:[{pmid:'41'}],clinical:[],evidence:{}},{articles:[],clinical:[{pmid:'41'}],evidence:{anchor:{supporting_quote:'Ελλάδα'}}}];
  const quantitative_parts=pieces.map((row,i)=>{
    const bytes=JSON.stringify(row),sha256=crypto.createHash('sha256').update(bytes).digest('hex');
    const file='quantitative_part_'+String(i).padStart(4,'0')+'_'+sha256.slice(0,16)+'.json';
    fs.writeFileSync(path.join(dir,file),bytes);
    return {file,sha256};
  });
  const manifest={quantitative_parts,clinical_evidence:{}};
  const hydrated=await compact.hydrate(manifest,async(file,expected)=>{
    const i=quantitative_parts.findIndex(x=>x.file===file);
    assert.equal(expected,quantitative_parts[i].sha256);
    return pieces[i];
  });
  assert.deepEqual(hydrated,compact.readSnapshot(manifest,dir));
  assert.equal(hydrated.clinical_evidence.evidence_registry.anchor.supporting_quote,'Ελλάδα');
  fs.writeFileSync(path.join(dir,quantitative_parts[0].file),'{}');
  assert.throws(()=>compact.readSnapshot(manifest,dir),/Mismatched/);
});

test('an exact citation registration is searchable without editing the reviewer response',()=>{
  const record={pmid:'42594052',study:{identifiers:[]}};
  const study={pmid:record.pmid,quantitative_only:true,details:{quantitative_extraction:[
    {record,citation_registration:{nct:'NCT05384496',source_kind:'curated_priority_citation'}}]}};
  const hits=charts.filterStudyTrials([{study}],'NCT05384496',{});
  assert.equal(hits.length,1);
  assert.deepEqual(record.study.identifiers,[]);
});

test('paired extraction and eligibility are distinct and require the same source',()=>{
  const design=require('../dist/study_design_display.js');
  const sha='a'.repeat(64);
  const record={stage:'R2',pmid:'42594052',decision:{status:'retain'},source_sha256:sha,
     study:{study_type:'interventional_trial'},validation:{decision_valid:false,quantitative_complete:true,source_sha256:sha}};
  const saved={record,stage:'R2',review_origin:'saved_paired_extraction',astra:{},paired_extraction:true};
  const study={pmid:record.pmid,details:{quantitative_extraction:[saved]}};
  assert.ok(compact.pairedDecision(saved));assert.ok(design.designInfo(study).is_trial);
  assert.equal(record.validation.decision_valid,false);
  for(const change of [{paired_extraction:false},{screening_only:true},{stage:'R3'},{astra:null},{review_origin:'other'}])
    assert.equal(compact.pairedDecision({...saved,...change}),false);
  record.validation.source_sha256='b'.repeat(64);
  assert.ok(!compact.pairedDecision(saved));assert.ok(!design.designInfo(study).is_trial);
  record.validation.source_sha256=sha;record.validation.quantitative_complete=false;
  assert.ok(!compact.pairedDecision(saved));
});
