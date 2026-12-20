"""Stage the adjudicated clinical website from saved reviews, entirely offline.

Run with PYTHONPATH=src python3 -m metamelanoma.astra_build. Neither the
frozen input nor website/dist are destinations. Model/retrieval transports are
not imported by this module. The compact review remains separate from the
clinical projection so abstract values can be reviewed even with a later R3.
"""
from __future__ import annotations

import argparse
from collections import defaultdict, Counter
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from . import binary_effects, clinical_classification, source_preference
from . import treatment_normalization as normalization
from . import treatment_map
from .fulltext_export import merge_fulltext_article
from .io import atomic_bytes, canonical, digest, now, owned
from .quantitative import months
from .quantitative_export import project_article, numeric
from .quantitative_parts import load_snapshot, save_snapshot

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT/'outputs/astra_site_20261218'
BASE = WORK/'baseline/quantitative_extraction.json'
SECTIONS = ('sample_sizes', 'binary', 'survival', 'effects')
STAGES = ('R2', 'R3')


def log(message):
    print(now(), message, flush=True)


def checksum(path):
    sha = sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(4*1024*1024), b''):
            sha.update(chunk)
    return sha.hexdigest()


def prefix(wrapper):
    return 'CE-' + digest(canonical({k:wrapper[k] for k in ('task_id','record')}))[:24] + '-'


def time_units(record):
    """Apply the project's time convention while retaining every original value."""
    for section, field in [('survival','time'),('binary','assessment_time')]:
        for row in record[section]:
            fields = [(field,'time_unit')]
            if section=='survival' and row['kind']=='median':
                fields += [(f,'unit') for f in ('estimate','ci_lower','ci_upper')]
            converted = set()
            for key,unit_key in fields:
                value, unit = row.get(key), row.get(unit_key)
                if not numeric(value) or unit == 'months':
                    continue
                if unit not in ('days','weeks','years') or value<0:
                    record['derivations'].append({'section':section,'id':row['id'],'field':key,
                        'method':'unverified_time_unit_held','original':value,'original_unit':unit})
                    row[key]='NA'
                    continue
                row[key] = months(value,unit)
                record['derivations'].append({'section':section,'id':row['id'],'field':key,
                    'method':'time_to_months','original':value,'original_unit':unit,'value':row[key]})
                converted.add(unit_key)
            for key in converted:
                row[key] = 'months'


def prepare_arm(arm,record):
    """Keep graph repairs reversible. No guessed drug or relationship is allowed."""
    original=deepcopy(arm)
    nodes={n['id']:n for n in arm['nodes']}
    used=set()
    def visit(key,parents):
        if key in parents or key not in nodes:
            raise ValueError('missing_or_cyclic_node')
        n=nodes[key]
        used.add(key)
        if n['kind'] in ('AND','OR','SEQUENTIAL'):
            if not n['children'] or len(n['children'])!=len(set(n['children'])):
                raise ValueError('ambiguous_children')
            children=[visit(child,parents|{key}) for child in n['children']]
            if len(children)==1:
                return children[0]
            n['children']=children
        elif n['kind']=='UNKNOWN' and n['children']:
            raise ValueError('unspecified_relationship')
        elif n['children'] or (n['kind']!='UNKNOWN' and n['name'] in ('','NA',None)):
            raise ValueError('malformed_leaf')
        return key
    try:
        if len(nodes)!=len(arm['nodes']):
            raise ValueError('duplicate_node')
        arm['root_id']=visit(arm['root_id'],set())
        if used!=set(nodes):
            raise ValueError('disconnected_nodes')
        arm['nodes']=[v for v in nodes.values() if len(v['children'])!=1]
        if original==arm:
            return
        method='one_child_operator_unwrapped'
    except ValueError as exc:
        method='regimen_held_'+str(exc)
        arm['regimen_label']=arm['label']
        arm['root_id']='unresolved'
        arm['nodes']=[{'id':'unresolved','kind':'UNKNOWN','name':'NA','children':[],
                       'dose':'NA','route':'NA','schedule':'NA'}]
    record['derivations'].append({'section':'arms','id':arm['id'],'field':'nodes',
                                  'method':method,'original':original})


def cited(value):
    if isinstance(value,dict):
        for key,item in value.items():
            if key=='evidence' and isinstance(item,list):
                yield from (v for v in item if isinstance(v,str))
            else:
                yield from cited(item)
    elif isinstance(value,list):
        for i in value:
            yield from cited(i)


def sources(item, record, report, wrapper):
    """Publish only referenced full-text excerpts. Never bundle a whole article."""
    if item['stage']=='R2':
        return [{'span_id':s['span_id'],'source_id':report+':citation','block_id':s['block_id'],
                 'text':s['text']} for s in item.get('source_spans',[])]
    path=owned(ROOT,item['packet_file'])
    raw=path.read_bytes()
    packet=json.loads(raw)
    if not (packet['id']==item['id'] and packet['identity_verified'] is True
            and packet['full_text_verified'] is True and packet['source_sha256']==record['source_sha256']):
        raise ValueError(f"R3 packet identity or verification mismatch on {item['id']}")
    if record.get('packet_sha256',digest(raw))!=digest(raw):
        raise ValueError(f"R3 packet SHA mismatch on {item['id']}")
    wrapper.update(source_proof_ref={'sha256':digest(raw),'bytes':len(raw)},reviewed_before_adjudication=True)
    needed=set(cited(record))
    out=[]
    for s in packet['spans']:
        if s['id'] not in needed:
            continue
        role='main' if s['document_role']=='main_article' else 'supplement'
        block=re.search(r'\bb\d+\b',s.get('location') or '')
        out.append({'span_id':s['id'],'source_id':report+':'+role+':'+s['source_id'],
                    'block_id':block[0] if block else s['id'],'text':s['text']})
    return out


def separate_administration(record):
    # An operator can carry an administration schedule in the raw R3 output.
    # Follow the same separation used in quantitative.validate; a sequence
    # schedule does not describe any one of its drug leaves.
    for arm in record['arms']:
        prepare_arm(arm,record)
        for node in arm['nodes']:
            if str(node.get('name','')).casefold() in ('observation only','observation alone'):
                record['derivations'].append({'section':'arms','id':arm['id'],'field':'nodes','node_id':node['id'],
                    'method':'observation_control_normalized','original':node['name']})
                node['name']='observation'
            if node['kind'] in ('AND','OR','SEQUENTIAL'):
                fields={k:node[k] for k in ('dose','route','schedule','name') if node.get(k) not in (None,'NA','')}
                if fields:
                    arm.setdefault('operator_administration',[]).append({'node_id':node['id'],**fields,'evidence':arm['evidence']})
                    record['derivations'].append({'section':'arms','id':arm['id'],'field':'nodes','node_id':node['id'],
                                                  'method':'operator_administration_separated','original':fields})
                    for key in fields:
                        node[key]='NA'


def native(item,pmid,report,old,anchors):
    if not item or item.get('historical'):
        if not old:
            raise ValueError(f'Historical stage missing for {pmid}')
        key=prefix(old)
        spans=[{'span_id':sid[len(key):],'source_id':s['source_id'],'block_id':s['block_id'],'text':s['supporting_quote']}
               for sid,s in anchors.get(key,{}).items()]
        wrapper={**old}
        if item:
            wrapper.update(record=item['record'],astra=item.get('astra',{}))
            wrapper['prior_binding']=key
            separate_administration(wrapper['record'])
        if wrapper['stage']=='R3':
            wrapper['reviewed_before_adjudication']=True
        return wrapper,spans
    record=item['record']
    if item['stage']!=record['stage'] or record['report_id']!=item['id'] or (record['pmid'] and str(record['pmid'])!=pmid):
        raise ValueError(f'Input identity mismatch {pmid}')
    # Source paths and transport metadata remain in the offline review log.
    for field in ('packet_path','document_coverage','attempt','provider','model','completed','effort',
                  'reviewer','packet_file','id','title','doi'):
        record.pop(field,None)
    record.update(pmid=pmid,report_id=report)
    screening_only=bool(item.get('screening_only'))
    if screening_only:
        if item['stage']!='R2' or any(record.get(k) for k in SECTIONS):
            raise ValueError(f'Invalid screening-only review {pmid}')
        record['source_sha256']=digest(canonical({'id':item['id'],'saved_screen':record['decision']}))
        record['study']={'comparison_structure':'NA','identifiers':[],'evidence':[]}
    for name in (*SECTIONS,'arms','populations','derivations','field_flags','other_outcomes'):
        record.setdefault(name,[])
    time_units(record)
    separate_administration(record)
    wrapper={'stage':item['stage'],'task_id':'astra-'+digest(canonical([item['id'],item['stage'],record['source_sha256']]))[:32],
             'record':record,'issues':record.get('field_validation_issues',[]),
             'screening_only':screening_only,'paired_extraction':not screening_only,
             'review_origin':'saved_screen' if screening_only else 'saved_paired_extraction',
             'astra':item.get('astra',{})}
    if screening_only:
        wrapper['binding_kind']='saved_screen_decision'
    return wrapper,sources(item,record,report,wrapper)


def result(wrapper):
    return {'task_id':wrapper['task_id'],
            'source':{'stage':wrapper['stage'],'main_full_text_verified':bool(wrapper.get('source_proof_ref'))},
            'validation':{'valid':True,'record':wrapper['record']}}


def project_one(pmid,items,saved,previous,anchors,reviews,drug_catalog,registry,actions):
    old={r['stage']:r for r in saved.get('records',[])}
    by_stage={**old,**items}
    if 'R2' not in by_stage:
        raise ValueError('No saved R2 disposition for '+pmid)
    citation={k:previous.get(k) for k in ('title','doi','year','first_author_surname','publication_hold')}
    for item in items.values():
        for key in ('title','doi','year','first_author_surname'):
            if item['citation'].get(key) and not citation.get(key):
                citation[key]=item['citation'][key]
    report=previous.get('report_id') or 'report-'+digest(next(iter(items.values()))['id'].encode())[:24]
    citation.update(pmid=pmid,report_id=report)
    wrappers=[]
    for stage in STAGES:
        if stage not in by_stage:
            continue
        item=items.get(stage)
        wrapper,spans=native(item,pmid,report,old.get(stage),anchors)
        record=wrapper['record']
        if record['pmid']!=pmid or record['report_id']!=report:
            raise ValueError(f'Canonical identity mismatch for {pmid} {stage}')
        if record['decision']['status'] not in ('retain','exclude','unclear'):
            raise ValueError(f'Unexpected clinical disposition for {pmid} {stage}')
        wrappers.append(wrapper)
        if stage=='R2':
            article,evidence=project_article(citation,result(wrapper),source_catalog={'spans':spans})
            registry.update(evidence)
            continue
        decision=record['decision']
        prior=reviews.get(pmid,{}) if not item or item.get('historical') else {}
        reviews[pmid]={**prior,'pmid':pmid,'task_id':wrapper['task_id'],'entered':True,
            'technical_state':prior.get('technical_state','complete'),'main_article_review_complete':True,
            'report_complete':prior.get('report_complete',False),'eligibility_finished':True,'review_finished':True,
            'R3_decision':decision['status'],'reason':decision['reason']}
        if item and not item.get('historical'):
            # December rounds did not produce pairwise R2-to-R3 outcome links.
            # Keep the native abstract, using only full-text outcomes for analysis
            # when available. This avoids two contributions from one report.
            if any(r.get('origin')=='own_report' for section in ('effects','survival','binary') for r in record[section]):
                for key in ('quantitative_results','comparisons','sample_size_records'):
                    article[key]=[]
                wrappers[0]['display_primary']=False
                wrapper['display_primary']=True
                actions.append({'pmid':pmid,'display_action':'R3_primary_R2_saved'})
        actions.extend(merge_fulltext_article(article,registry,citation,result(wrapper),
            wrappers[0]['record'],drug_catalog,reviews[pmid]['report_complete'],source_catalog={'spans':spans}))
    return {'pmid':pmid,'records':wrappers},article


def update_counts(payload,reviews,actions,timestamp):
    about=payload['about_progress']
    about['as_of']=timestamp
    compact=payload['articles']
    ids=[a['pmid'] for a in compact]
    if len(ids)!=len(set(ids)) or set(ids)!={a['pmid'] for a in payload['clinical_evidence']['articles']}:
        raise ValueError('Duplicated or missing public citation')
    for stage in STAGES:
        wrappers=[r for a in compact for r in a['records'] if r['stage']==stage]
        counts=Counter(r['record']['decision']['status'] for r in wrappers)
        screening_only=sum(bool(r.get('screening_only')) for r in wrappers)
        about['stages'][stage].update(entered=len(wrappers),screening_finished=len(wrappers),retained=counts['retain'],
            excluded=counts['exclude'],unclear=counts['unclear'],screening_only=screening_only,
            paired_quantitative_reviews=sum(bool(r.get('paired_extraction')) for r in wrappers),
            unclear_reports=[{'pmid':r['record']['pmid'],'reason':r['record']['decision']['reason']}
                             for r in wrappers if r['record']['decision']['status']=='unclear'])
    payload['clinical_evidence']['as_of']=timestamp
    payload['fulltext_assessment'].update(reports=list(reviews.values()),display_reconciliation=actions,
        planned_reports=len(reviews),main_article_extraction_finished=about['stages']['R3']['screening_finished'],
        full_report_extraction_finished=sum(v['report_complete'] for v in reviews.values()))
    payload.update(scope_pmids=ids,authorized_scope_pmids=ids,as_of=timestamp,
                   sampling={'method':'saved_cohort_and_supplemental_reviews','total':len(ids)})


def apply_citation_metadata(baseline,articles):
    # The priority search kept curated registration links on the citation,
    # outside the reviewer text. Use only exact identifiers on this same DOI
    # and publication; do not infer a trial from the article title or drugs.
    source=ROOT/'outputs/melanoma_supplemental_r1_20261204/identity/ready/priority.jsonl'
    with source.open('rb') as file:
        for line in file:
            row=json.loads(line)
            pmid=row['record_id'].removeprefix('pmid:')
            if pmid not in baseline or not row.get('trial_identifiers'):
                continue
            if row['doi'].casefold()!=(articles[pmid].get('doi') or '').casefold():
                raise ValueError('Citation DOI mismatch for '+pmid)
            wrappers=baseline[pmid]['records']
            known={v['id'] for w in wrappers for v in w['record']['study'].get('identifiers',[])
                   if isinstance(v,dict) and str(v.get('id','')).startswith('NCT')}
            if known:
                continue
            if len(row['trial_identifiers'])!=1 or not re.fullmatch(r'NCT[0-9]{8}',row['trial_identifiers'][0]):
                raise ValueError('Ambiguous priority registration')
            wrappers[0]['citation_registration']={'nct':row['trial_identifiers'][0],
                'source_kind':'curated_priority_citation','doi':row['doi'],'row_sha256':digest(line)}


def project(path):
    log('Reading frozen website')
    payload=load_snapshot(BASE)
    baseline={a['pmid']:a for a in payload['articles']}
    clinical=payload['clinical_evidence']
    old_articles={a['pmid']:a for a in clinical['articles']}
    reviews={r['pmid']:r for r in payload['fulltext_assessment']['reports']}
    anchors=defaultdict(dict)
    registry=clinical['evidence_registry']
    for key,value in registry.items():
        anchors[key[:28]][key]=value
    catalog=json.loads((ROOT/'config/drug_catalog.json').read_bytes())
    log('Indexing adjudicated reviews')
    offsets=defaultdict(dict)
    sha=sha256()
    with path.open('rb') as f:
        pos=0
        for line in f:
            sha.update(line)
            item=json.loads(line)
            pmid=item['id'].removeprefix('pmid:')
            stage=item['stage']
            if stage not in STAGES or not (pmid.isdigit() or pmid.startswith('doi:')) or stage in offsets[pmid]:
                raise ValueError(f'Malformed or repeated stage {pmid} {stage}')
            offsets[pmid][stage]=pos
            pos+=len(line)
        actions=[a for a in payload['fulltext_assessment']['display_reconciliation'] if a['pmid'] not in offsets]
        changed={'articles':[],'clinical_evidence':{'articles':[],'evidence_registry':registry}}
        for i,(pmid,records) in enumerate(offsets.items()):
            items={}
            for stage,loc in records.items():
                f.seek(loc)
                items[stage]=json.loads(f.readline())
            if i%1000==0:
                log(f'Projecting {i}/{len(offsets)} saved publications')
            try:
                if pmid in ('27528584','27743875') and pmid in baseline:
                    raise ValueError('User-excluded study reintroduced')
                for old in baseline.get(pmid,{}).get('records',[]):
                    for key in anchors[prefix(old)]:
                        registry.pop(key,None)
                compact,article=project_one(pmid,items,baseline.get(pmid,{}),old_articles.get(pmid,{}),
                                             anchors,reviews,catalog,registry,actions)
            except Exception as e:
                raise ValueError(f'Projection error {pmid}, {list(items)}') from e
            baseline[pmid]=compact
            old_articles[pmid]=article
            changed['articles'].append(compact)
            changed['clinical_evidence']['articles'].append(article)
    apply_citation_metadata(baseline,old_articles)
    payload['articles']=list(baseline.values())
    clinical['articles']=list(old_articles.values())
    payload['astra_release']={'adjudicated_input_sha256':sha.hexdigest(),'baseline_sha256':checksum(BASE),
        'stages':dict(Counter(stage for stages in offsets.values() for stage in stages)),
        'publications':len(offsets),'human_pending_source':'ChatGPT','new_model_requests':0,
        'excludes_curve_digitization':True}
    update_counts(payload,reviews,actions,now())
    log('Applying source preference and calculation rules')
    source_preference.apply(ROOT,changed)
    binary_effects.apply(changed)
    return payload,changed['clinical_evidence']['articles']


def projection_exceptions(payload):
    rows=[]
    for compact in payload['articles']:
        for wrapper in compact['records']:
            if 'astra' not in wrapper:
                continue
            record=wrapper['record']
            scope={'pmid':compact['pmid'],'stage':wrapper['stage']}
            for d in record.get('derivations',[]):
                if 'held' in d.get('method',''):
                    rows.append({**scope,**{k:d[k] for k in ('section','id','field','method')},
                                 'original':d['original'].get('label') if isinstance(d['original'],dict) else d['original']})
            pops={p['id'] for p in record.get('populations',[])}
            for section in ('binary','effects','survival'):
                for r in record.get(section,[]):
                    if r.get('origin')=='own_report' and r['population_id'] not in pops:
                        rows.append({**scope,'section':section,'id':r['id'],'field':'population_id',
                                     'method':'unlinked_population','original':r['population_id']})
    return {'count':len(rows),'publications':len({r['pmid'] for r in rows}),
        'by_reason':dict(Counter(r['method'] for r in rows)),
        'reports_by_reason':{k:len({r['pmid'] for r in rows if r['method']==k}) for k in sorted({r['method'] for r in rows})},
        'rows':rows}


def stage_code(stage):
    if stage.parent!=WORK or stage.is_symlink() or stage.name in ('baseline','..','.'):
        raise ValueError('Staging path must be a separate build directory inside '+str(WORK))
    for folder,exts in [('src/metamelanoma',{'.py'}),('website/scripts',{'.cjs','.R','.py'}),
                        ('website/dist',{'.js','.html','.css'}),('website/config',{'.json'}),
                        ('config',{'.json'})]:
        output=stage/folder
        output.mkdir(exist_ok=True,parents=True)
        for source in (ROOT/folder).iterdir():
            if not source.is_file() or source.suffix not in exts or source.name.startswith('.'):
                continue
            if folder=='config' and source.name not in ('comparison_result_reviews.json',
                'sample_size_link_reviews.json','single_arm_denominator_reviews.json',
                'phase_comparison_sources.json','treatment_registry.json','drug_catalog.json'):
                continue
            if source.name.startswith('drug_type_review.'):
                continue
            shutil.copyfile(source,output/source.name)
    (stage/'website/dist/data').mkdir(exist_ok=True)


def regimens(stage,payload,changed):
    log('Preparing source-bound regimens')
    clinical=payload['clinical_evidence']
    by_id={a['pmid']:i for i,a in enumerate(clinical['articles'])}
    # Project in small batches to avoid the V8 single-document limit. The shared
    # regimen engine operates independently on each clinical article.
    for start in range(0,len(changed),500):
        log(f'Regimens {start}/{len(changed)}')
        subset={'record_kind':clinical['record_kind'],'articles':changed[start:start+500]}
        run=subprocess.run(['node','website/scripts/regimen_projection.cjs'],cwd=stage,
                           input=canonical(subset),capture_output=True,timeout=240)
        if run.returncode:
            raise ValueError(run.stderr.decode()[-2500:])
        out=json.loads(run.stdout)
        clinical['treatment_normalization']=out['treatment_normalization']
        for a in out['articles']:
            clinical['articles'][by_id[a['pmid']]]=a
        changed[start:start+500]=[None]*len(subset['articles'])


def checked(stage):
    checker="""const fs=require('node:fs'),dir='website/dist/data';
    const q=require('./website/dist/quantitative_extraction.js');
    const p=q.readSnapshot(JSON.parse(fs.readFileSync(dir+'/quantitative_extraction.json')),dir);
    q.checked(p);require('./website/dist/clinical_evidence.js').checked(p.clinical_evidence);
    console.log('Verified clinical and screening snapshots for '+p.articles.length+' publications');"""
    subprocess.run(['node','-e',checker],cwd=stage,check=True)


def downstream(stage,parts):
    if 'defaults' in parts:
        log('Building treatment-map defaults and study previews')
        receipt=treatment_map.refresh_defaults(stage)
        log({k:receipt.get(k) for k in ('layout_count','analysis_count','network_reference_note')})
        if receipt.get('study_browse_default_sha256'):
            from . import study_indexes
            study_indexes.build(stage)
    for name in ('build_new_findings','underpowered_studies','phase_comparison','trial_outcomes'):
        if 'tables' in parts or name in parts:
            log('Building '+name)
            subprocess.run(['node','website/scripts/'+name+'.cjs',str(stage)],cwd=stage,check=True)


def build(stage,path,parts):
    os.environ['NODE_OPTIONS']='--max-old-space-size=12288'
    stage_code(stage)
    dest=stage/normalization.SOURCE
    if 'project' in parts:
        payload,changed=project(path)
        exceptions=projection_exceptions(payload)
        atomic_bytes(stage/'projection_exceptions.json',canonical(exceptions))
        if stage.name in ('stage','final_stage'):
            atomic_bytes(WORK/'projection_exceptions.json',canonical(exceptions))
        regimens(stage,payload,changed)
        log('Writing quantitative parts')
        source=save_snapshot(dest,payload)
        summary={k:{f:v for f,v in d.items() if f!='unclear_reports'} for k,d in payload['about_progress']['stages'].items()}
        log(summary)
        atomic_bytes(stage/'clinical_build.json',canonical({'summary':summary,**payload['astra_release'],
            'quantitative_manifest_sha256':digest(source),'clinical_content_sha256':payload['clinical_evidence']['content_sha256']}))
    elif set(parts)&{'classify','map','normalize'}:
        source=dest.read_bytes()
        log('Restoring clinical snapshot')
        payload=load_snapshot(dest,manifest_bytes=source)
    if 'check' in parts:
        checked(stage)
    if 'classify' in parts:
        log('Classifying clinical results')
        classes=clinical_classification.write(stage,payload,source_bytes=source)
        log({k:classes['summary'][k] for k in ['results','samples','records']})
    if 'normalize' in parts:
        log('Normalizing treatments and building treatment map')
        prepared=normalization.build(stage,payload,source_bytes=source)
        log('Saving treatment files')
        receipt=normalization._save(stage,prepared)
        log(receipt['treatment_map'])
        del prepared
    elif 'map' in parts:
        log('Building map from normalization artifact')
        prepared=treatment_map.build(stage,payload,
            normalizations=json.loads((stage/normalization.PUBLIC).read_bytes()),
            registry=json.loads((stage/normalization.REGISTRY).read_bytes()),
            source_bytes=source,source_path=normalization.SOURCE)
        log(treatment_map.save(stage,prepared))
        del prepared
    if 'payload' in locals():
        del payload
    downstream(stage,parts)
    log('Offline staging finished')


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--stage',default='stage')
    cli.add_argument('--input',default='adjudicated.jsonl')
    cli.add_argument('--steps',nargs='+',default='project check classify normalize defaults tables'.split())
    args=cli.parse_args()
    build(WORK/args.stage,WORK/args.input,args.steps)
