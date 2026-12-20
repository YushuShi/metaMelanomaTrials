'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const review = require('../dist/complementary_review.js');
const [paper,models] = review.definitions;
const paperRow = {pmid:'123', group:'Enrollment',field:'Enrolled N',source_a:'Abstract: 119',source_b:'Results: 165',recommendation:'Check participant flow'};
const modelRow = {pmid:'456',group:'Survival',field:'mPFS',gpt:'7',opus:'>7',recommendation:'Check <Figure> & supplement'};
test('paper conflicts display independently labelled source statements and model disagreements show separate extractions',()=>{
  const payload={schema_version:1,paper_conflicts:[paperRow],model_disagreements:[modelRow]};
  const html=review.tableHTML(review.orderedRows(payload,paper),paper);
  assert.match(html,/>Abstract: 119<.*>Results: 165</);
  assert.match(html,/>Decision or review note</);
  assert.doesNotMatch(html,/GPT extraction/);
  const other=review.tableHTML(review.orderedRows(payload,models),models);
  assert.match(other,/>ChatGPT \(provisional\)<.*>Claude<.*>7<.*>&gt;7</);
  assert.match(other,/href="https:\/\/pubmed.ncbi.nlm.nih.gov\/456\/"/);
  assert.match(other,/Check &lt;Figure&gt; &amp; supplement/);
  assert.doesNotMatch(other,/Abstract: 119/);
  assert.throws(()=>review.orderedRows({...payload,model_disagreements:[{...modelRow,pmid:'45?redirect'}]},models));
  assert.throws(()=>review.orderedRows({...payload,paper_conflicts:[{...paperRow,source_b:''}]},paper));
});
const astra = {csv:'metaMelanomaTrials_human_adjudication_20261218_091500.csv',reports:1234,rows:30000,as_of:'2026-12-18',screening:1000,extraction:29000};
test('the unresolved queue describes the provisional rule and downloads only a local, timestamped CSV',()=>{
  const html=review.queueHTML(astra);
  assert.match(html,/href="\.\/data\/metaMelanomaTrials_human_adjudication_20261218_091500\.csv" download>Download full CSV/);
  assert.match(html,/As of 2026-12-18/);
  assert.match(html,/30,000 discrepancies.*1,234 reports.*1,000 screening.*29,000 extraction/);
  assert.match(html,/Astra’s resolved decisions.*unresolved R2 and R3.*ChatGPT.*provisionally.*stays empty/);
  assert.doesNotMatch(review.queueHTML({...astra,csv:'../secret.csv'}),/href=/);
  assert.doesNotMatch(review.queueHTML(),/Astra|download/);
});
test('DOI-only reports, missing ChatGPT values and issue IDs survive filtering and rendering',()=>{
  const a={...modelRow,pmid:'',doi:'10.1200/JCO.2025.43.16_suppl.9555',id:'issue-abc',gpt:null};
  const b={...modelRow,doi:'10.1158/1078-0432.CCR-26-1089',id:'issue-def',gpt:'No matching structured entry for this scope'};
  const rows=review.orderedRows({schema_version:1,model_disagreements:[a,b]},models);
  for (const query of ['https://doi.org/'+a.doi.toLowerCase(),'doi: 10.1200/JCO','ISSUE-ABC'])
    assert.deepEqual(review.pageOf(rows,'',query,0).rows,[a]);
  assert.deepEqual(review.pageOf(rows,'','PMID: 456',0).rows,[b]);
  assert.deepEqual(review.pageOf(rows,'','ccr-26',0).rows,[b]);
  assert.equal(review.pageOf(rows,'','mpfs',0).rows.length,2);
  const html=review.tableHTML(rows,models,astra);
  assert.match(html,/>Astra review</);
  assert.match(html,/href="https:\/\/doi.org\/10.1200\/JCO.2025.43.16_suppl.9555"/);
  assert.equal((html.match(/pubmed.ncbi.nlm.nih.gov/g)||[]).length,1);
  assert.match(html,/issue-abc.*<em>Not recorded<\/em>.*&gt;7/);
  assert.match(html,/No matching structured entry for this scope/);
  assert.throws(()=>review.orderedRows({schema_version:1,model_disagreements:[{...a,doi:''}]},models));
});
test('a large review queue renders one page, accepts page jumps and resets on a new search',async t=>{
  const rows=Array.from({length:30000},(_,i)=>({...modelRow,pmid:String(10000000+i),id:'id-'+i}));
  const payload={schema_version:1,paper_conflicts:[paperRow],model_disagreements:rows,astra};
  t.mock.method(global,'fetch',async()=>({ok:true,json:async()=>payload}));
  function element() {
    const children = new Map();
    return {value:'',innerHTML:'',setAttribute(){},insertAdjacentHTML(_,html){this.innerHTML+=html;},
      querySelector(selector){if(!children.has(selector))children.set(selector,element());return children.get(selector);},
      querySelectorAll(){return [element(),element()];},addEventListener(type,fn){this[type]=fn;}};
  }
  const host={ownerDocument:{createElement:element},replaceChildren(...sections){this.sections=sections;}};
  await review.create(host).load();
  const [queue,paperSection]=host.sections;
  assert.match(queue.innerHTML,/Human adjudication.*Download full CSV/s);
  assert.match(paperSection.innerHTML,/Inconsistencies within papers/);
  const table=queue.querySelector('[role="region"]');
  const jump=queue.querySelector('.review-pagination').querySelector('input');
  assert.equal(jump.max,3000);
  assert.equal((table.innerHTML.match(/pubmed.ncbi.nlm.nih.gov/g)||[]).length,10);
  jump.value='3000';
  jump.change();
  assert.match(table.innerHTML,/10029999/);
  const search=queue.querySelector('input[type="search"]');
  search.value='10000001';
  search.input();
  assert.match(table.innerHTML,/10000001/);
  assert.equal(jump.value,1);
  assert.equal(queue.querySelector('.review-pagination').hidden,true);
});
test('group and PMID filtering precede pagination and preserve multiple findings per article',()=>{
  const rows=Array.from({length:24},(_,i)=>({...modelRow,pmid:String(1000+Math.floor(i/2)),group:i<22?'Events':'Other',field:`Outcome ${i}`}));
  const payload={schema_version:1,model_disagreements:rows};
  const ordered=review.orderedRows(payload,models);
  const selected=review.pageOf(ordered,'Events','',2);
  assert.equal(selected.pages,3);
  assert.equal(selected.rows.length,2);
  assert.equal(selected.total,22);
  const filtered=review.pageOf(ordered,'Events','1001',2);
  assert.equal(filtered.page,0);
  assert.deepEqual(filtered.rows.map(row=>row.pmid),['1001','1001']);
  assert.equal(review.pageOf(ordered,'Other','1001',0).total,0);
  assert.equal((review.tableHTML(filtered.rows,models).match(/scope="rowgroup"/g)||[]).length,1);
});
test('About provides the contact and retains an independent link to the earlier report',()=>{
  const html=fs.readFileSync(require.resolve('../dist/index.html'),'utf8');
  const about=html.slice(html.indexOf('id="view-about"'),html.indexOf('<footer'));
  assert.match(about,/Yushu Shi at <a href="mailto:shiyushu2006@gmail.com">/);
  assert.match(about,/id="complementary-review"/);
  assert.match(about,/href="\.\/reviews\/outcome_review\.html"/);
  assert.ok(html.indexOf('src="./complementary_review.js"')<html.indexOf('src="./about_article_progress.js"'));
});

test('only the selected main source is identified as current',()=>{
  const main={...paperRow,main_text_side:'source_b'};
  assert.match(review.tableHTML([main],paper),/<strong>Results: 165<\/strong>/);
  const amended={...main,main_text_value:'Table 1 gives 160.'};
  const html=review.tableHTML([amended],paper);
  assert.match(html,/Table 1 gives 160/);
  assert.doesNotMatch(html,/<strong>Results: 165/);
});
