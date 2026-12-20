"""Read-only adapters to saved, paired clinical reviews. No remote or model access."""
import csv
from pathlib import Path
import json
from copy import deepcopy

ROOT=Path(__file__).resolve().parents[2]
D=ROOT/"outputs/dual_screen_20261204"
REG=D/"r2_quantitative_repair"
B=ROOT/"outputs/r3_plots_20261215"
S=ROOT/"outputs/r2_uncertain_858_20261212"
T=ROOT/"outputs/discrepancy_snapshots"
SOURCE=T/"metaMelanomaTrials_R2_R3_discrepancies_Astra_Ultra_2026-12-18_165702_EST.csv"
W=ROOT/"outputs/astra_site_20261218"
def read(p):
    return json.loads(p.read_bytes())
def lines(p):
    with p.open("rb") as f:
        yield from map(json.loads,f)
def rows(p):
    with p.open(encoding="utf-8-sig",newline="") as f:
        yield from csv.DictReader(f)
def metadata():
    meta={}
    for a in lines(ROOT/"outputs/melanoma_supplemental_r1_20261204/retrieval/candidates.jsonl"):
        key='pmid:'+str(a['pmid']) if a.get('pmid') else 'doi:'+str(a.get('doi') or '').lower()
        meta[key]={'year':a['year'],'first_author_surname':str((a.get('authors') or [''])[0] or '').partition(' ')[0]}
    for a in rows(B/'current_status.csv'):
        if a['year']:meta.setdefault(a['id'],{})['year']=a['year']
    # Bibliographic controls supplied by the investigator in the pipeline audit.
    for key,author,year in (('pmid:42594052','Lochrin',2026),('pmid:16980601','Gogas',2006),
            ('pmid:20120033','Bhatt',2010),('pmid:37956739','Lian',2024),
            ('doi:10.1200/jco.2025.43.16_suppl.9555','Lochrin',2025)):
        meta.setdefault(key,{}).update(first_author_surname=author,year=year)
    return meta

def citation(a,ident,meta):
    value={k:a.get(k) or '' for k in ('title','doi','year','pmid','first_author_surname')}
    value.update({k:v for k,v in meta.get(ident,{}).items() if v})
    value['pmid']=str(value['pmid'])
    value['year']=int(value['year']) if str(value['year']).isdigit() else None
    value['report_id']=ident
    return value

def decision(vote,spans):
    vote=vote or {}
    refs=vote.get('evidence') or []
    if isinstance(refs,str):
        refs=[s['span_id'] for s in spans if refs in s.get('text','')]
    return {'status':vote.get('status','unclear'),'reason':vote.get('reason',''),
            'reason_code':vote.get('reason_code') or {'retain':'eligible','exclude':'excluded','unclear':'unresolved'}.get(vote.get('status'),'unresolved'),
            'evidence':refs}

def abstracts(meta):
    reg={a['id']:a for a in lines(REG/'current_extraction_register.jsonl')}
    for a in lines(D/'r2/r2_pairs.jsonl'):
        ident=a['id']
        case=reg.get(ident,{})
        native=[];spans=[]
        if case.get('two_validated_reviews'):
            for v in ('sol','opus'):
                src=read(REG/case['reviewers'][v]['result'])
                assert src['id']==ident and src['verification']['valid'] and src['verification']['quantitative_complete']
                if not spans:spans=src['source_spans']
                native.append(src['extraction'])
            assert native[0]['source_sha256']==native[1]['source_sha256']
        votes=[a['reviews'][k] for k in ('sol','opus')]
        if a['decision_origin']=='user_title_only_rule':
            votes=[dict(status='exclude',reason=a['disposition_reason'],reason_code='title_only')]*2
        if not native:native=[{},{}]
        for obj,v in zip(native,votes):
            obj.update(stage="R2",report_id=ident,pmid=str(a['pmid'] or ''),decision=decision(v,spans))
        yield {'id':ident,'citation':citation(a,ident,meta),'stage':'R2','source_spans':spans,
               'screening_only':not bool(spans),'record':native[0]},native[1]
    for a in lines(S/'R2_articles.jsonl'):
        ident=a['record_id']
        reviewers=[a['reviewers'][k] for k in ('sol','opus')]
        if not all(t.get('decision') for t in reviewers):continue
        native=[];spans=[]
        for lane in reviewers:
            r=lane['extraction'] if a['both_quantitative_reviews_complete'] else {}
            sp=r.pop('source_spans',[])
            if not spans:spans=sp
            r.update(decision=decision(lane['decision'],spans),stage='R2',report_id=ident,pmid=str(a['pmid']))
            native.append(r)
        yield {'id':ident,'citation':citation(a,ident,meta),'stage':'R2','source_spans':spans,
               'screening_only':not bool(spans),'record':native[0]},native[1]

def fulltexts(meta):
    def one(a,docs,path,sha):
        ident=a['id']
        for doc in docs:
            assert doc.get('source_sha256',sha)==sha
            doc.update(stage='R3',pmid=str(a['pmid']),report_id=ident,source_sha256=sha)
        return {'id':ident,'stage':'R3','citation':citation(a,ident,meta),
                'packet_file':str(path.relative_to(ROOT)),'record':docs[0]},docs[1]
    for a in lines(D/'review/paired_review.jsonl'):
        docs=[read(D/a[k]) for k in ('luna','haiku')]
        assert a['id']==docs[0]['id']==docs[1]['id']
        yield one(docs[0],docs,D/a['source'],a['source_sha256'])
    for a in rows(B/'current_status.csv'):
        if a['group']!='B' or not (a['luna_decision'] and a['haiku_decision'] and a['record']):continue
        obj=read(B/a['record'])
        pair=[obj['r3_independent'][key] for key in ('luna','haiku')]
        assert all(r['article_id']==a['id'] and r['source_sha256']==obj['access']['source_sha256'] for r in pair)
        p=Path(obj['access']['packet_file'])
        if 'sources_cache' in p.parts:p=B.joinpath(*p.parts[p.parts.index('sources_cache'):])
        yield one(a,[r['record'] for r in pair],p,obj['access']['source_sha256'])

def sample():
    W.mkdir(exist_ok=True)
    meta=metadata()
    r3=[];want=set()
    for a,_ in fulltexts(meta):
        if len(r3)<8 or ('r3_plots_20261215' in a['packet_file'] and len(r3)<14):
            r3.append(a);want.add(a['id'])
        if len(r3)==14:break
    with (W/'sample.jsonl').open('w') as f:
        for i,(a,_) in enumerate(abstracts(meta)):
            if i<10 or a['id'] in want:
                print(json.dumps(a),file=f)
                want.discard(a['id'])
                if not want and i>=10:break
        for a in r3:print(json.dumps(a),file=f)
if __name__=='__main__':sample()
