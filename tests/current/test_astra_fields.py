"""Frozen-row replay safety. No study or model service is used here."""
import unittest
from copy import deepcopy
from metamelanoma.astra_fields import apply_new
from metamelanoma.astra_queue import ASTRA

def issue(g,c,d,cat='Different values'):
    return {'ChatGPT field and source location':g,'Claude field and source location':c,ASTRA:d,'Category':cat}

class TestResolution(unittest.TestCase):
    def test_report_specific_fields_do_not_replace_other_measurements(self):
        rec={'binary':[dict(id='c',numerator=11,denominator=52,endpoint='CR',cutoff='NA')]}
        peer={'binary':[dict(id='X',numerator=13,denominator=47,endpoint='PR',cutoff='2026')]}
        r=issue('binary[c].denominator','binary[X].denominator','Claude — 47 evaluable patients.')
        keep=issue('binary[c].cutoff','binary[X].cutoff','Unresolved')
        res,_=apply_new(rec,peer,[(1,r,'claude'),(2,keep,'human')])
        self.assertEqual(res['binary'],[dict(id='c',numerator=11,denominator=47,endpoint='CR',cutoff='NA')])

    def test_claude_row_import_is_relinked(self):
        rec={'populations':[dict(id='p1',label='Prior therapy')],'arms':[],'sample_sizes':[]}
        peer={'populations':[dict(id='p1',label='New therapy',parent_id='NA')],
              'arms':[dict(id='a',label='Intervention',population_id='p1')],
              'sample_sizes':[dict(id='N',n=8,arm_id='a',population_id='p1',result_id='NA')]}
        source=deepcopy(peer)
        r=issue('','sample_sizes[N]','Claude — The intervention had eight participants.')
        result,_=apply_new(rec,peer,[(1,r,'claude')])
        n=result['sample_sizes'][0]
        self.assertEqual(result['arms'][0]['id'],n['arm_id'])
        self.assertNotEqual(n['population_id'],'p1')
        self.assertEqual(n['population_id'],result['populations'][1]['id'])
        self.assertEqual(source,peer)

    def test_unconfirmed_population_cannot_change_the_site(self):
        rec={'sample_sizes':[]}
        peer={'sample_sizes':[dict(id='N',n=8,arm_id='a',population_id='missing')]}
        r=issue('','sample_sizes[N]','Claude — Eight.')
        new,actions=apply_new(rec,peer,[(9,r,'claude')])
        self.assertEqual(new,{'sample_sizes':[]})
        self.assertTrue(actions[9].startswith('human|'))

    def test_unprinted_numerator_and_denominator_only(self):
        rec={'binary':[{'id':'a','percentage':50,'denominator':10,'numerator':5}]}
        peer={'binary':[{'id':'b','denominator':10,'numerator':'NA'}]}
        a=issue('binary.0.numerator','binary.0.numerator','Mark the count as derived — keep the reported rate.')
        b=issue('','binary.0','Keep the denominator separate — no rate.')
        new,_=apply_new(rec,peer,[(1,a,'custom'),(2,b,'claude')])
        self.assertEqual(new['binary'],[dict(id='a',numerator='NA',denominator=10,percentage=50)])

    def test_distinct_response_categories_are_preserved(self):
        rec={'binary':[dict(id='recist',endpoint='CR',numerator=8),
                       dict(id='surgical',endpoint='CR',endpoint_definition='Surgical CR',numerator=2)]}
        base=deepcopy(rec)
        r=issue('binary.1.numerator','binary.0.numerator','Claude — RECIST recorded eight complete responses. Two surgical.')
        new,_=apply_new(rec,{},[(1,r,'claude')])
        self.assertEqual(new,base)
