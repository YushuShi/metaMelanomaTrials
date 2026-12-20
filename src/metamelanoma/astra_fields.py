"""Merge explicit field-level decisions on independent reviews, never by array zip."""
import re
from copy import deepcopy
from .astra_queue import decision

OUTCOMES=('binary','effects','other_outcomes','survival')
TABLES=('populations','arms','sample_sizes',*OUTCOMES)

def fields(row,who):
    text=row[who+' field and source location'].partition(' | ')[0].split('.record.')[-1].removeprefix('extraction.')
    return [
        token[1:-1] if token.startswith('[') else token for token in re.findall(r'\[[^\]]+\]|[^.\[\]]+',text)]

def at(rec,path):
    for key in path:
        if isinstance(rec,list):
            rec=rec[int(key)] if key.isdecimal() else next(v for v in rec if v.get("id")==key)
        else:rec=rec[key]
    return rec

def norm(v):
    return " ".join(str(v).casefold().split())

def uniq(*groups):
    return list(dict.fromkeys(s for group in groups for s in (group or []) if isinstance(s,str)))

class Merge:
    def __init__(self,g,c):
        self.g,self.c=g,c
        self.changes={}
        self.mapped={}
        self.dropped=set()
        self.taken={r.get("id") for t in TABLES for r in g.get(t,[])}
        self.source={(t,r.get("id")):r for t in TABLES for r in c.get(t,[])}

    def attach(self,table,key):
        """Import required population/arm along with the result, in GPT's ID space."""
        if key in ('','NA',None):return 'NA'
        if (table,key) in self.mapped:return self.mapped[table,key]
        peer=self.source.get((table,key))
        if not peer:raise ValueError("Missing referenced "+table+" record")
        row=deepcopy(peer)
        if table in ("populations","arms"):
            attributes=['label','scope','melanoma_only','cutoff'] if table=='populations' else ['label']
            for base in self.g.get(table,[]):
                if all(norm(base.get(k))==norm(row.get(k)) for k in attributes):
                    if table=='arms' and self.attach("populations",row.get("population_id"))!=base.get("population_id"):continue
                    self.mapped[table,key]=base["id"]
                    return base["id"]
        fresh="astra_c_"+str(key)
        while fresh in self.taken:fresh+="_c"
        self.taken.add(fresh)
        self.mapped[table,key]=row['id']=fresh
        for col in ('population_id','parent_id','arm_id','intervention_arm_id','reference_arm_id','comparator_arm_id'):
            if col in row:row[col]=self.attach('arms' if 'arm' in col else 'populations',row[col])
        # Never pull in an unadjudicated estimate or create a dangling result link.
        if row.get('result_id') not in (None,'NA',''):
            dest=next((self.mapped[t,row['result_id']] for t in OUTCOMES if (t,row['result_id']) in self.mapped),None)
            if not dest:raise ValueError("Check the target of the accepted result-specific count")
            row['result_id']=dest
        if row.get('component_ids'):
            if not all(('sample_sizes',i) in self.mapped for i in row['component_ids']):raise ValueError("Verify the component counts before summing")
            row['component_ids']=[self.mapped['sample_sizes',i] for i in row['component_ids']]
        display=row.get('display_n') or {}
        if display.get('count_ids'):
            if all(('sample_sizes',i) in self.mapped for i in display['count_ids']):
                display['count_ids']=[self.mapped['sample_sizes',i] for i in display['count_ids']]
            else:row['display_n']={'status':'missing','n':'NA','count_purpose':'NA','count_ids':[]}
        # An identical re-encounter of the same observation gets no additional weight.
        if table not in ('arms','populations'):
            def signature(x):return {k:v for k,v in x.items() if k not in ('evidence','id','field_flags','display_n','derived_ci')}
            for base in self.g.get(table,[]):
                if signature(base)==signature(row):
                    self.mapped[table,key]=base['id']
                    return base['id']
        self.g.setdefault(table,[]).append(row)
        return fresh

    def add(self,path):
        peer=at(self.c,path[:2])
        return self.attach(path[0],peer['id'])

    def put(self,gpath,cpath,blank=False):
        base=at(self.g,gpath[:-1])
        name=gpath[-1]
        peer=at(self.c,cpath[:-1]) if not blank else {}
        if not blank and name!=cpath[-1]:raise ValueError("Inspect the matching field in each review")
        value='NA' if blank else deepcopy(peer.get(name,'NA'))
        if name in ('arm_id','population_id') and not blank:value=self.attach('arms' if name=='arm_id' else 'populations',value)
        if name=='nodes':
            if blank:raise ValueError('Verify the product names in this regimen')
            for k in ('root_id','label'):base[k]=peer[k]
        if name=='outcome_status':
            if blank:raise ValueError('Separate the ancillary finding from clinical treatment outcomes')
            self.g['quantitative_review']=deepcopy(peer)
            return
        # Avoid substituting an event count into the wrong denominator.
        if name in ('numerator','denominator') and value!='NA':
            n,d=(value,base.get('denominator')) if name=='numerator' else (base.get('numerator'),value)
            if isinstance(n,(int,float)) and isinstance(d,(int,float)) and n>d:
                raise ValueError('Check that events and denominator use the same population')
            if base.get("percentage") not in (None,"NA") and isinstance(n,(int,float)) and isinstance(d,(int,float)) and d and isinstance(base['percentage'],(int,float)) and abs(100*n/d-base['percentage'])>0.55:
                raise ValueError('Reconcile the numerator, denominator and reported rate')
        base[name]=value
        if name in ('denominator','analysis_n') and 'display_n' in base:
            base['display_n']={'status':'missing','n':'NA','count_purpose':'NA','count_ids':[]}
        if name in ('denominator','numerator') and 'derived_ci' in base:
            base['derived_ci']={k:'NA' for k in base['derived_ci']} if isinstance(base['derived_ci'],dict) else 'NA'
        if peer.get('evidence'):base['evidence']=uniq(base.get('evidence'),peer.get('evidence'))

    def drop(self,path):
        node=at(self.g,path[:2])
        if path[0]=='sample_sizes' and any(node['id'] in x.get('component_ids',[]) for x in self.g.get('sample_sizes',[])):
            raise ValueError('Check the dependent aggregate before removing the component')
        if path[0] in OUTCOMES and any(node.get('id')==x.get('result_id') for x in self.g.get('sample_sizes',[])):
            raise ValueError('Check the result-specific sample size before removing this observation')
        self.dropped.add(id(node))

    def apply(self,r,action):
        g,c=fields(r,'ChatGPT'),fields(r,'Claude')
        d=decision(r)
        if not self.g:raise ValueError('Missing paired review')
        if action=='neither':
            if not g:return "Omitted unsupported Claude proposal"
            if len(g)==2 and g[0] in (*OUTCOMES,'sample_sizes'):
                self.drop(g)
                return 'Omitted unsupported observation'
            self.put(g,c,True)
            return 'Left disputed field unreported'
        if action=='claude':
            if not c:raise ValueError('No field address for the accepted value')
            if not g:
                if d.startswith("Keep the denominator separate"):
                    return "Denominator-only observation retained in adjudication notes, no inferred event or second estimate"
                return 'Added accepted Claude observation '+self.add(c)
            if d.startswith("Claude — RECIST recorded eight complete responses"):
                target=at(self.g,g[:2])
                if (target.get('numerator')==2 and 'surgical' in norm(target.get('endpoint_definition'))
                    and any(b.get('endpoint')=='CR' and b.get('numerator')==8 and b.get('arm_id')==target.get('arm_id')
                            and b.get('population_id')==target.get('population_id') for b in self.g['binary'])):
                    return "RECIST and surgical complete responses already recorded separately"
                raise ValueError("Confirm separate RECIST and surgical response categories.")
            if d.startswith("Claude — Table 1 identifies patient 4") and at(self.g,g[:2]).get('endpoint')=='AE_discontinuation':
                return "Broad toxicity counted separately in adjudication note. Kept specific discontinuation count."
            if len(g)==2 and g[0] in OUTCOMES:
                self.add(c)
                self.drop(g)
                return 'Replaced observation in its accepted scope'
            self.put(g,c)
            return 'Copied accepted field with its source references'
        if action=='both':
            # Both reviewers often describe one result across two representations.
            # The written adjudication preserves secondary terminology and context.
            if not g or not c:return "One shared observation retained once across paired findings"
            if r['Category'].startswith('Different numbers') and g[0] in (*OUTCOMES,'sample_sizes'):
                # A secondary cohort, p-value or nested count in an adjudication does
                # not make a second independent comparison. Keep the separate scope
                # and its exact result in the report's notes, outside pooled estimates.
                return 'Preserved both scopes in the adjudication note with one primary observation'
            if g[0]=='other_outcomes' and c[0] in ('effects','survival','binary') and len(c)==len(g)==2:
                self.add(c)
                self.drop(g)
                return 'Kept structured result once'
            return 'One result with complementary context in adjudication note'
        if action=='custom':
            if d.startswith("Mark the count as derived"):
                self.put(g,c,True)
                return 'Preserved reported rate and denominator, excluded inferred count from reported fields'
            if d.startswith('Keep only the disease-specific'):
                if g and at(self.g,g[:2]).get('endpoint')=='OS':self.drop(g)
                return 'Omitted duplicate OS representation of DSS'
            if d.startswith('Keep three-to-one'):
                base=at(self.g,g[:2])
                base.update(unit='ratio',estimate=3)
                return 'Restored source ratio'
            if d.startswith('Use main Table 3') and any(v.get('estimate')==0.92 and v.get('ci_lower')==0.28 and v.get('ci_upper')==3 for v in self.g['effects']):
                self.drop(g)
                return 'Retained Table 3 HR once'
            if d.startswith(('Keep separately — five of six','Keep only for nasopharyngeal')):
                self.drop(g)
                return 'Removed non-melanoma subgroup from melanoma estimates'
            raise ValueError('Verify the scope of the proposed correction before using it')
        raise ValueError('Confirm this field against its staged source')

    def finish(self):
        for table in (*OUTCOMES,'sample_sizes'):
            if table in self.g:self.g[table]=[x for x in self.g[table] if id(x) not in self.dropped]
        ids={x['id'] for x in self.g.get('sample_sizes',[])}
        for table in OUTCOMES:
            for v in self.g.get(table,[]):
                display=v.get('display_n') or {}
                if set(display.get('count_ids',[]))-ids:
                    v['display_n']={'status':'missing','n':'NA','count_purpose':'NA','count_ids':[]}
        return self.g

def apply_new(original,peer,items):
    changes={}
    merge=Merge(original,peer)
    for i,r,a in items:
        if a in ('ignore','gpt','human'):continue
        # Roll back attachments as a unit when a proposal cannot be safely linked.
        sizes={k:len(original[k]) for k in TABLES if k in original}
        prev=dict(merge.mapped)
        try:changes[i]=merge.apply(r,a)
        except (KeyError,ValueError,IndexError,TypeError,StopIteration) as e:
            for k in TABLES:
                if k in sizes:del original[k][sizes[k]:]
                else:original.pop(k,None)
            merge.mapped=prev
            changes[i]='human|'+(str(e) if isinstance(e,ValueError) else 'Confirm the recorded field and population link.')
    return merge.finish(),changes
