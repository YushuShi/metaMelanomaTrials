"""Check the frozen review, effective screening and pending ChatGPT field bindings."""
from collections import defaultdict,Counter
from itertools import chain
from .astra_records import *
from .astra_apply import prior
from .astra_fields import fields,at,TABLES
from .astra_queue import screening_status,GPT_STATUS
from .complementary_amendments import _get

def run():
    info=read(W/'queue_summary.json')
    path=W/info['csv']
    mapping={int(row['Astra snapshot row']):row for row in rows(path)}
    assert info['rows']==len(mapping)
    log={v['row']:v for v in lines(W/'application_log.jsonl')}
    assert len(log)==45185 and {i for i,r in log.items() if r['action']=='human'}==mapping.keys()
    by=defaultdict(list)
    active=Counter()
    for i,r in enumerate(rows(SOURCE),1):
        key=r['Report ID'],r['Stage']
        if i in mapping:
            for label in ('PMID','DOI','ChatGPT','Claude','Discrepancy location','Stage','Report ID'):
                assert r[label]==mapping[i][label]
        by[key].append((i,r,log[i]['action']))
    results=iter(lines(W/'adjudicated.jsonl'))
    failures=[];checks=Counter()
    for obj,peer in chain(abstracts({}),fulltexts({}),prior(by)):
        item=next(results)
        assert item['id']==obj['id'] and item['stage']==obj['stage']
        record=item['record'];old=obj['record']
        issues=by[obj['id'],obj['stage']]
        if item.get('historical'):checks['November']+=1
        for i,r,a in issues:
            if r['Review step']=='Screening':
                checks['screening']+=1
                status=record['decision']['status']
                assert status==screening_status(r),(i,status,screening_status(r))
                if status!=old['decision']['status']:checks['eligibility_changed']+=1
                if a=='human':assert old['decision']==record['decision']
                continue
            if a!='human':continue
            if not r['ChatGPT field and source location']:
                checks['no GPT counterpart']+=1
                continue
            try:
                if item.get('historical'):
                    path=r['ChatGPT field and source location'].partition(' |')[0].partition('#')[2].partition('/record')[2]
                    g=_get(old,path);v=_get(record,path)
                else:
                    path=fields(r,'ChatGPT')
                    if path[0] in TABLES and len(path)>1:
                        key=at(old,path[:2])['id']
                        orig=at(old,path[:2])
                        actual=next(x for x in record[path[0]] if x['id']==key)
                        if len(path)==2:
                            # Inspect only the contested clinical value(s); other fields
                            # can have independent explicit corrections on the same row.
                            comparable=('n','estimate','ci_lower','ci_upper','numerator','denominator','percentage','endpoint')
                            g={k:orig[k] for k in comparable if k in orig}
                            v={k:actual[k] for k in g}
                        else:
                            g=orig.get(path[2]);v=actual.get(path[2])
                    else:
                        g=at(old,path);v=at(record,path)
                if g!=v:
                    failures.append((i,item['id'],str(path),'changed',str(g)[:90],str(v)[:90]))
                else:checks['pending GPT matches']+=1
            except (StopIteration,ValueError,KeyError,IndexError,TypeError) as exc:
                failures.append((i,item['id'],str(path),type(exc).__name__,str(exc)[:90]))
        active[(item['stage'],record['decision']['status'])]+=1
    assert next(results,None) is None
    print(checks,active)
    (W/'field_checks.json').write_text(json.dumps({'checks':checks,'failures':failures},indent=2))
    print(len(failures),failures[:7])
if __name__=='__main__':run()
