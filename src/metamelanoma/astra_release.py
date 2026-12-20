"""Validate and install one complete offline release on localhost. Never modify source reviews."""
from hashlib import sha256
import os,shutil,json
from pathlib import Path
from .astra_records import ROOT,W,T,read,rows,SOURCE
from .quantitative_parts import PART
from .io import atomic_bytes,canonical

STAGE=W/'final_stage'
WEB=Path('website/dist')
TARGET=ROOT/WEB
ORIGINAL=W/'before_install'
def sha(path):
    h=sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

def copy(src,dest):
    dest.parent.mkdir(parents=True,exist_ok=True)
    if dest.exists() and sha(src)==sha(dest):return
    part=dest.with_name('.'+dest.name+'.astra-'+str(os.getpid()))
    shutil.copyfile(src,part)
    if sha(src)!=sha(part):raise IOError(src)
    os.replace(part,dest)

def queue():
    info=read(W/'queue_summary.json')
    assert not read(W/'field_checks.json')['failures']
    assert sha(SOURCE)==info['source_sha256']
    review=read(W/'complementary_review.json')
    assert review['paper_conflicts']==read(W/'baseline/complementary_review.json')['paper_conflicts']
    ids=[r['Issue ID'] for r in rows(W/info['csv'])]
    assert len(set(ids))==info['rows']==len(ids)
    assert ids==[r['id'] for r in review['model_disagreements']]
    assert review['astra']['csv']==info['csv']
    copy(W/info['csv'],T/info['csv'])
    return info

def install():
    info=queue()
    src=STAGE/WEB/'data'
    manifest=read(src/'quantitative_extraction.json')
    build=read(STAGE/'clinical_build.json')
    version=read(src/'treatment_map_version.json')
    assert build['adjudicated_input_sha256']==sha(W/'adjudicated.jsonl')
    assert version['source_file_sha256']==sha(src/'quantitative_extraction.json')==build['quantitative_manifest_sha256']
    assert version['clinical_content_sha256']==build['clinical_content_sha256']
    assert version['about_progress']['stages']==manifest['about_progress']['stages']
    for field,name in [('graph_file','treatment_map'),('default_snapshot','treatment_map_default'),
                       ('study_network_defaults','study_network_defaults'),('study_browse_default','study_browse_default')]:
        assert version[field+'_sha256']==sha(src/(name+'.json')),field
    names=[]
    for part in manifest['quantitative_parts']:
        name=part['file']
        assert PART.fullmatch(name) and sha(src/name)==part['sha256']
        names.append(name)
    for name in ('clinical_classifications','treatment_normalization_audit','treatment_normalizations',
                 'treatment_review_queue','trial_outcomes','phase_comparison','underpowered_studies','new_findings',
                 'study_browse_default','study_network_defaults','treatment_map','treatment_map_default'):
        names.append(name+'.json')
    names.append('treatment_review_queue.csv')
    from .study_indexes import verified_files
    names.extend(verified_files(src, version))
    expired=[]
    if version.get('network_reference_sha256'):
        assert sha(src/'treatment_network_reference.json')==version['network_reference_sha256']
        names.append('treatment_network_reference.json')
    else:expired=['data/treatment_network_reference.json']
    # Publish the version stamp last. Existing readers can continue to use the
    # previous manifest until the new parts and the graph have all been placed.
    files={'data/'+name:src/name for name in names}
    from .astra_detail_index import build as build_index
    build_index(src/'quantitative_extraction.json')
    files['data/study_detail_index.json']=src/'study_detail_index.json'
    for ext in ('html','json','txt'):
        name='drug_type_review.'+ext
        files[name]=STAGE/WEB/name
    for k in ('single_arm_denominators.js','treatment_network_authors.js','treatment_registry.js'):
        if (STAGE/WEB/k).exists():files[k]=STAGE/WEB/k
    files['data/'+info['csv']]=W/info['csv']
    files['data/complementary_review.json']=W/'complementary_review.json'
    # The About page can also load this article-level snapshot on its own.
    atomic_bytes(STAGE/'article_review_progress.json',canonical(version['about_progress']))
    files['data/article_review_progress.json']=STAGE/'article_review_progress.json'
    if (W/'latest_retrieval.json').is_file():
        # The article date follows a successful retrieval of an included document.
        proof=read(W/'latest_retrieval.json')
        logged=read(ROOT/proof['receipt'])['requests']
        assert any(r.get('status')==200 and r.get('sha256')==proof['sha256'] and r.get('at')==proof['at'] for r in logged)
        fresh=read(TARGET/'data/evidence_freshness.json')
        fresh['last_information_fetch_at']=max(fresh['last_information_fetch_at'],proof['at'])
        atomic_bytes(STAGE/'evidence_freshness.json',canonical(fresh))
        files['data/evidence_freshness.json']=STAGE/'evidence_freshness.json'
    files['data/quantitative_extraction.json']=src/'quantitative_extraction.json'
    files['data/treatment_map_version.json']=src/'treatment_map_version.json'
    for name,path in files.items():
        if not path.is_file():raise FileNotFoundError(path)
    for name,value in version['producer_sha256'].items():
        if name.startswith('website/dist/') and Path(name).name in files:
            file=files[Path(name).name]
        else:file=ROOT/name
        if sha(file)!=value:raise ValueError('Producer mismatch: '+name)
    for name in [*files,*expired]:
        target=TARGET/name
        if target.exists() and not (ORIGINAL/name).exists():copy(target,ORIGINAL/name)
    written=[]
    try:
        for name,path in files.items():
            copy(path,TARGET/name)
            written.append(name)
        for name in expired:
            if (TARGET/name).exists():
                if sha(TARGET/name)!=sha(ORIGINAL/name):raise ValueError('Prior cache changed')
                os.replace(TARGET/name,ORIGINAL/name)
                written.append(name)
        receipt={'completed':True,'queue':info,'build':build,'version':{k:v for k,v in version.items() if k not in ('about_progress','producer_sha256')},
                 'installed':{name:sha(TARGET/name) for name in files}}
        atomic_bytes(W/'installed.json',canonical(receipt))
    except BaseException:
        for name in reversed(written):
            if (ORIGINAL/name).is_file():copy(ORIGINAL/name,TARGET/name)
        raise
    print('Installed',len(files),'verified files including',len(manifest['quantitative_parts']),'quantitative parts')
if __name__=='__main__':install()
