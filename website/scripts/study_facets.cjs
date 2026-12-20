#!/usr/bin/env node
// node --max-old-space-size=8192 website/scripts/study_facets.cjs [release root]
// Studies with zero or one clinical filter and no treatment or endpoint.
// Pass --verify to compare every saved view against direct recomputation.
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const Charts = require('../dist/app.js');
const Filters = require('../dist/advanced_filters.js');
const Quantitative = require('../dist/quantitative_extraction.js');
const Cells = require('../dist/study_cells.js');
const {prepare} = require('./study_browse_defaults.cjs');

const verify = process.argv.includes('--verify');
const root = path.resolve(process.argv.slice(2).find(arg => arg !== '--verify') || path.join(__dirname, '../..'));
const dir = path.join(root, 'website/dist/data');
const digest = bytes => createHash('sha256').update(bytes).digest('hex');
function bytes(name) {
  const file = path.join(dir, name + '.json');
  return fs.existsSync(file) ? fs.readFileSync(file) : zlib.gunzipSync(fs.readFileSync(file + '.gz'));
}
const read = name => JSON.parse(bytes(name));
const version = read('treatment_map_version');
const {source, graph, summary, rows: preview} = read('study_browse_default');

function preparedEvidence() {
  const manifest = bytes('quantitative_extraction');
  const norms = read('treatment_normalizations');
  if (!source || !graph || source !== digest(manifest) || source !== version.source_file_sha256 ||
      graph !== version.graph_content_sha256 || source !== norms.source_file_sha256 ||
      norms.content_sha256 !== version.normalization_content_sha256) {
    throw new Error('The Studies preview, normalizations and evidence must come from the same release.');
  }
  const snapshot = Quantitative.readSnapshot(JSON.parse(manifest), dir);
  const clinical = snapshot.clinical_evidence.content_sha256;
  if (!clinical || clinical !== version.clinical_content_sha256 || clinical !== norms.clinical_content_sha256)
    throw new Error('Clinical evidence version mismatch.');
  return {...prepare(snapshot, norms), clinical};
}

const {studies, registry, labels, clinical} = preparedEvidence();
const classifications = read('clinical_classifications');
if (classifications.schema_version !== 1 || !classifications.classification_version ||
    classifications.source_file_sha256 !== source || classifications.clinical_content_sha256 !== clinical ||
    classifications.content_sha256 !== version.clinical_classification_content_sha256) {
  throw new Error('Clinical classifications must match the Studies release.');
}

function menu(trialsOnly) {
  const selection = {
    trials_only: trialsOnly, include_history: false, comparator: '', intervention: '',
    endpoint: '', measure: '', include_orr: false, orr_only: false,
    treatment_labels: labels, evidence_registry: registry,
    clinical_classifications: classifications, clinical_content_sha256: clinical
  };
  // Mirror advancedEvidence() and renderAdvancedFilters() using the original
  // report, result and sample bindings, including sample-only reports.
  const base = Charts.filterStudies(studies, selection);
  const options = Charts.advancedBrowseOptions(selection);
  const total = Filters.browseSummary(options.browseMatchesFor(base)).report_count;
  const facets = Filters.browseFacets(base, Filters.resetSelections(), options);
  if ((!trialsOnly && total !== summary.report_count) || !facets.length ||
      facets.some(facet => facet.summary.report_count !== total || facet.options[0].count !== total)) {
    throw new Error('Inconsistent Studies report counts.');
  }
  if (trialsOnly && preview.every(row => typeof row.prepared_is_trial === 'boolean'))
    assert.equal(total, new Set(preview.filter(row => row.prepared_is_trial).map(row => row.study.pmid)).size);
  console.error(trialsOnly ? 'Trials only' : 'All', total, 'reports,', facets.length, 'facets');
  return {trialsOnly, base, options, facets};
}

const all = menu(false), trials = menu(true);
// Keep the original pre-presentation membership. A narrower intersection
// may legitimately restore a row which lacked a displayable total before.
const positions=new Map(all.base.map((match,id)=>[match.study.report_id,id]));
const candidates={};
assert.deepEqual(all.base.filter(match => Charts.studyDesignInfo(match.study).is_trial).map(match => match.study.report_id),
                 trials.base.map(match => match.study.report_id));

// With just one choice selected, browseFacets drops that selection while
// counting its own dimension. Reuse those original counts, and run the same
// engine on the narrowed source matches for all other dimensions.
function selectedMenu(scope, matches, key, value) {
  const fields = Filters.browseFacets(matches, {}, scope.options);
  return fields.map(field => {
    if (field.key !== key) return field;
    const original = scope.facets.find(item => item.key === key);
    const select = choice => ({...choice, selected: choice.value === value});
    return {...original, active: true, visible: true, value,
      choices: original.choices.map(select), options: original.options.map(select)};
  });
}

const views = {}, pending = [];
const shards = path.join(dir, 'study_filters');
fs.mkdirSync(shards, {recursive: true});
function save(scope, key, value, matches, rows) {
  const facet = scope.facets.find(item => item.key === key);
  const choice = facet.choices.find(item => item.value === value);
  if (!choice.available) { assert.equal(rows.length, 0); return; }
  const facets = selectedMenu(scope, matches, key, value);
  const id = JSON.stringify([scope.trialsOnly, key, value]);
  assert.equal(new Set(rows.map(row => row.study.pmid)).size, choice.count, id);
  assert.ok(facets.every(f => f.key === key || f.summary.report_count === choice.count), id);
  if (verify || (key === 'setting' && value === 'neoadjuvant_perioperative')) {
    const selections = Filters.normalizeSelections({[key]: value});
    const direct = Filters.filterBrowseMatches(scope.base, selections, scope.options).map(Charts.advancedPopulationMatch);
    assert.deepEqual(rows, Cells.prepare(scope.options.browseMatchesFor(direct), registry), id);
    assert.deepEqual(facets, Filters.browseFacets(scope.base, selections, scope.options), id);
  }
  const file = 'clinical_' + pending.length;
  const output = path.join(shards, file + '.json.gz'), tmp = output + '.tmp-' + process.pid;
  const body = JSON.stringify({rows, facets}) + '\n';
  const sha256 = digest(body);
  fs.writeFileSync(tmp, zlib.gzipSync(body, {level: 5}));
  assert.equal(digest(zlib.gunzipSync(fs.readFileSync(tmp))), sha256);
  views[id] = {file, sha256};
  pending.push({tmp, output});
  console.error(id, rows.length, 'rows');
}
for (const field of all.facets) {
  for (const {value, available} of field.choices) {
    if (!available) continue;
    const selections = Filters.normalizeSelections({[field.key]: value});
    const matches = Filters.filterBrowseMatches(all.base, selections, all.options);
    candidates[JSON.stringify([field.key,value])]=matches.map(match=>positions.get(match.study.report_id));
    const visible = all.options.browseMatchesFor(matches.map(Charts.advancedPopulationMatch));
    const rows = Cells.prepare(visible, registry);
    save(all, field.key, value, matches, rows);
    const trialMatches = matches.filter(match => Charts.studyDesignInfo(match.study).is_trial);
    const trialRows = rows.filter(row => row.prepared_is_trial);
    assert.ok(rows.every((row, i) => row.prepared_is_trial === Charts.studyDesignInfo(visible[i].source_study || visible[i].study).is_trial));
    save(trials, field.key, value, trialMatches, trialRows);
  }
}
const body = JSON.stringify({source, graph, all: all.facets, trials: trials.facets, views,candidates}) + '\n';
const output = path.join(dir, 'study_facets.json'), tmp = output + '.tmp-' + process.pid;
fs.writeFileSync(tmp, body);
for (const shard of pending) fs.renameSync(shard.tmp, shard.output);
fs.renameSync(tmp, output);
process.stdout.write(JSON.stringify({
  hashes: {study_facets_sha256: digest(body)},
  producers: ['website/scripts/study_facets.cjs', 'website/scripts/study_browse_defaults.cjs',
    'website/dist/app.js', 'website/dist/advanced_filters.js', 'website/dist/study_cells.js']
}));
