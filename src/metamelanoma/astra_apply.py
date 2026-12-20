"""Create an offline revision and a human-only review queue from the frozen snapshot."""
from collections import Counter,defaultdict
from datetime import datetime
from zoneinfo import ZoneInfo
from hashlib import sha256
import json,csv,os
from .astra_records import W,T,SOURCE,rows,read,metadata,abstracts,fulltexts
from .astra_queue import classify,decision,screening_status,GPT_STATUS,ASTRA
from .astra_fields import apply_new,OUTCOMES
from .astra_november import apply_old

def write(obj,handle):
    print(json.dumps(obj,ensure_ascii=False,separators=(',',':')),file=handle)

def prior(issues):
    want={(r['PMID'],r['Stage']) for group in issues.values() for _,r,_ in group if 'November' in r['Review batch']}
    baseline=read(W/'baseline/quantitative_extraction.json')
    cite={a['pmid']:{k:a.get(k) for k in ('pmid','report_id','doi','year','title','first_author_surname')}
          for a in baseline['clinical_evidence']['articles']}
    for obj in baseline['articles']:
        for rec in obj['records']:
            if (obj['pmid'],rec['stage']) in want:
                yield {'id':'pmid:'+obj['pmid'],'stage':rec['stage'],'record':rec['record'],'citation':cite[obj['pmid']],'historical':True},None

def resolve(item,peer,group,reason):
    rec=item['record']
    screen=[t for t in group if t[1]['Review step']=='Screening']
    extra=[t for t in group if t[1]['Review step']!='Screening']
    assert len(screen)<=1
    outcome={}
    definitive=False
    if screen:
        i,r,a=screen[0]
        previous=rec['decision']['status']
        vote=screening_status(r)
        if previous!=r[GPT_STATUS].lower():
            raise ValueError((item['id'],item['stage'],previous,r[GPT_STATUS]))
        if a!='human':
            if (vote=='retain' and previous!='retain' and peer and peer['decision']['status']=='retain' and not extra
                and not any(rec.get(k) for k in OUTCOMES)):
                rec=item['record']=peer
            evidence=peer['decision'] if peer and a=='claude' else rec['decision']
            rec['decision']={**rec['decision'],'status':vote,'reason':decision(r),
                             'reason_code':'eligible' if vote=='retain' else 'excluded',
                             'evidence':evidence.get('evidence',[]) if evidence['status']==vote else []}
            outcome[i]='Applied eligibility '+previous+' to '+vote
            definitive=vote=='exclude'
    elif rec['decision']['status']=='exclude' and peer and peer['decision']['status']=='exclude':
        definitive=True
    if extra:
        if item.get('historical'):
            rec,applied=apply_old(rec,extra)
        else:rec,applied=apply_new(rec,peer,extra)
        item['record']=rec
        outcome.update(applied)
    log=[];notes=[];counts=Counter()
    for idx,r,a in group:
        desc=outcome.get(idx,'')
        if desc.startswith('human|'):
            a,reason[idx]=desc.split('|',1)
            desc=''
        if a=='human' and definitive and r['Review step']!='Screening':
            a='audit_only'
            desc='Excluded at this stage. Kept in audit record.'
        if a=='human':
            desc='Provisional ChatGPT field retained, including missing values'
        if a in ('both','custom','neither','claude','gpt'):
            note={'row':idx,'field':r['Discrepancy location'],'resolution':decision(r),
                  'basis':'rule-assisted' if '[Rule-assisted]' in r[ASTRA] else 'direct review'}
            if a=='both' and r['Category'].startswith('Different numbers'):
                note.update(observations=[r['ChatGPT'],r['Claude']],scope=r['Population, treatment or analysis'])
            notes.append(note)
        if a in ('claude','both','neither','custom') and not desc:raise ValueError((idx,a))
        counts[a]+=1
        log.append((idx,r,a,desc or reason[idx]))
    item['astra']={'actions':dict(counts),'human_review_rows':[idx for idx,r,a,_ in log if a=='human'],
                   'pending_fields':[{'row':idx,'field':r['Discrepancy location']} for idx,r,a,_ in log if a=='human'],
                   'notes':notes,'provisional_source':'ChatGPT' if counts['human'] else None}
    return log

def export(log,reason):
    now=datetime.now(ZoneInfo('America/New_York'))
    name='metaMelanomaTrials_human_adjudication_'+now.strftime('%Y-%m-%d_%H%M%S_%Z')+'.csv'
    with (W/'application_log.jsonl').open('w') as out:
        for i,r,a,desc in sorted(log):
            write(dict(row=i,id=r['Report ID'],stage=r['Stage'],action=a,applied=desc),out)
    def rank(t):
        i,r,a,d=t
        return (r['Review step']!='Screening',r['Category'] in ('Possible scope match','Unmatched scope'),r['Stage'],r['PMID'],i)
    human=sorted((t for t in log if t[2]=='human'),key=rank)
    by=Counter((r['Stage'],r['Review step']) for _,r,_,_ in human)
    data=read(W/'baseline/complementary_review.json')
    meta={'csv':name,'reports':len({r['Report ID'] for _,r,_,_ in human}),'rows':len(human),
          'as_of':now.strftime('%Y-%m-%d %H:%M %Z'),'screening':sum(by[s,'Screening'] for s in ('R2','R3'))}
    meta['extraction']=meta['rows']-meta['screening']
    queue=data['model_disagreements']=[]
    data['astra']=meta
    headers=['PMID','Discrepancy location','ChatGPT','Claude',ASTRA,'Why human review is needed','Provisional source',
             'Human decision','Reviewer notes','Stage','Review step','Category','Clinical topic','Population, treatment or analysis',
             'ChatGPT field','Claude field','DOI','Publication title','Review batch','Report ID','Issue ID','Astra snapshot row']
    with (W/name).open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=headers,extrasaction='ignore',quoting=csv.QUOTE_ALL)
        writer.writeheader()
        for i,r,a,d in human:
            def field(w):return r[w+' field and source location'].partition(' | ')[0].partition('#')[-1]
            scope=r['Population, treatment or analysis']
            ident='A26-'+str(i).zfill(5)
            writer.writerow({**r,'Why human review is needed':reason[i],'Provisional source':'ChatGPT (blank if absent)',
                             'ChatGPT field':field('ChatGPT'),'Claude field':field('Claude'),'Issue ID':ident,'Astra snapshot row':i})
            queue.append(dict(group=r['Stage']+' · '+('Screening' if r['Review step']=='Screening' else r['Clinical topic'] or 'Extraction'),
                   gpt=r['ChatGPT'],opus=r['Claude'],pmid=r['PMID'],doi=r['DOI'],id=ident,
                   field=r['Discrepancy location']+(' · '+scope if scope else ''),
                   recommendation=decision(r)+' '+reason[i]))
    with (W/'complementary_review.json').open('w') as f:write(data,f)
    summary=dict(meta,by_stage={str(k):v for k,v in by.items()},actions=Counter(x[2] for x in log),
                 distinct={s:len({r['Report ID'] for i,r,a,d in human if r['Stage']==s}) for s in ('R2','R3')},
                 source=SOURCE.name,source_sha256=sha256(SOURCE.read_bytes()).hexdigest())
    (W/'queue_summary.json').write_text(json.dumps(summary,indent=2))
    print(summary,flush=True)

def main():
    assert sha256(SOURCE.read_bytes()).hexdigest()=='f6314cc5c105a8f832b8ae87dcb80046d9937b970eb842d324d6b55aba702ede'
    issues=defaultdict(list);reason={};log=[]
    for i,r in enumerate(rows(SOURCE),1):
        a,reason[i]=classify(r)
        issues[r['Report ID'],r['Stage']].append((i,r,a))
    meta=metadata()
    seen=set()
    with (W/'pending.jsonl').open('w') as f:
        for gen in (abstracts(meta),fulltexts(meta),prior(issues)):
            for obj,peer in gen:
                key=(obj['id'],obj['stage'])
                assert key not in seen,key
                seen.add(key)
                group=issues.pop(key,[])
                log.extend(resolve(obj,peer,group,reason))
                write(obj,f)
            print(len(seen),'stages processed,',len(issues),'remaining discrepancy groups',flush=True)
    assert not issues,(len(issues),list(issues)[:10])
    assert len(log)==len(reason)
    export(log,reason)
    os.replace(W/'pending.jsonl',W/'adjudicated.jsonl')

if __name__=='__main__':main()
