"""Address single-publication detail from the signed parts without loading every report."""
from .astra_records import read,W
from .io import atomic_bytes,canonical,digest
from collections import defaultdict
import json

def build(path):
    source=path.read_bytes()
    m=json.loads(source)
    native={};records={};evidence=defaultdict(set);citations={}
    for i,item in enumerate(m['quantitative_parts']):
        data=path.with_name(item['file']).read_bytes()
        if digest(data)!=item['sha256']:raise ValueError(item['file'])
        part=json.loads(data)
        for a in part['articles']:
            native[a['pmid']]=i
        for a in part['clinical']:
            rid=a['report_id']
            if rid in records:raise ValueError(rid)
            records[rid]=(a['pmid'],i)
            for row in a['quantitative_results']+a['sample_size_records']:
                for key in row.get('evidence_ids',[]):citations[key]=rid
                for n in row.get('reported_numbers',[]):
                    for key in n.get('evidence_ids',[]):citations[key]=rid
        for key,span in part['evidence'].items():
            rid=span['source_id'].split(':')[0]
            if rid in records:evidence[rid].add(i)
            if key in citations:evidence[citations[key]].add(i)
    assert len(records)==len(native)==len(m['scope_pmids'])
    output={'source':digest(source),'reports':{rid:[pmid,native[pmid],c,sorted(evidence[rid])] for rid,(pmid,c) in records.items()}}
    atomic_bytes(path.with_name('study_detail_index.json'),canonical(output))
    return len(records)

if __name__=='__main__':print(build(W/'final_stage/website/dist/data/quantitative_extraction.json'))
