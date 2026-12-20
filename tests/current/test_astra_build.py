"""Offline checks for the supplemental publication adapter."""
import json
from pathlib import Path
import tempfile
import unittest

from metamelanoma.astra_build import native, prepare_arm, time_units
from metamelanoma.io import canonical, digest
from metamelanoma.quantitative_parts import load_snapshot, save_snapshot


class AstraBuildTests(unittest.TestCase):
    def test_complete_snapshot_reassembles_and_fails_closed_if_part_changed(self):
        payload = {'articles':[{'pmid':str(i)} for i in range(5)],
            'clinical_evidence':{'articles':[{'title':str(i)+'–🍃'} for i in range(5)],
                'evidence_registry':{str(i):{'supporting_quote':'v'+str(i)} for i in range(6)}}}
        expected=digest(canonical(payload['clinical_evidence']))
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp).resolve()/'quantitative_extraction.json'
            path.write_bytes(canonical(payload))
            self.assertEqual(load_snapshot(path),payload)
            manifest=json.loads(save_snapshot(path,payload,part_bytes=18))
            self.assertGreater(len(manifest['quantitative_parts']),3)
            self.assertEqual(load_snapshot(path),payload)
            self.assertEqual(expected,payload['clinical_evidence']['content_sha256'])
            path.with_name(manifest['quantitative_parts'][1]['file']).write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError,'Mismatched'):
                load_snapshot(path)

    def test_abstract_screen_is_distinguishable_from_complete_extraction(self):
        item={'stage':'R2','id':'pmid:123','screening_only':True,
              'record':{'pmid':'123','report_id':'pmid:123','stage':'R2',
                        'decision':{'status':'retain','reason':'Used treatment'}}}
        wrapper,spans=native(item,'123','report-'+'a'*24,None,{})
        self.assertTrue(wrapper['screening_only'])
        self.assertFalse(wrapper['paired_extraction'])
        self.assertEqual(wrapper['record']['effects'],[])
        self.assertEqual(spans,[])

    def test_derivation_does_not_label_raw_day_values_as_months(self):
        record={'binary':[],'derivations':[],'survival':[
            {'id':'surv1','kind':'median','estimate':212,'ci_lower':147,'ci_upper':811,'unit':'days'},
            {'id':'surv2','kind':'median','estimate':20,'unit':'NA'}]}
        time_units(record)
        self.assertAlmostEqual(record['survival'][0]['estimate'],212*12/365.25)
        self.assertEqual(record['survival'][1]['estimate'],'NA')
        self.assertEqual([d['original'] for d in record['derivations']],[212,147,811,20])

    def test_unknown_relationship_does_not_become_a_combination(self):
        arm={'id':'a','root_id':'u','label':'Drug A and Drug B, timing unknown',
             'nodes':[{'kind':'UNKNOWN','id':'u','children':['a','b']},
                      {'kind':'drug','name':'Drug A','id':'a','children':[]},
                      {'kind':'drug','name':'Drug B','id':'b','children':[]}]}
        record={'derivations':[]}
        prepare_arm(arm,record)
        self.assertEqual(arm['nodes'][0]['kind'],'UNKNOWN')
        self.assertEqual(arm['label'],arm['regimen_label'])
        self.assertEqual(len(record['derivations'][0]['original']['nodes']),3)


if __name__=='__main__':
    unittest.main()
