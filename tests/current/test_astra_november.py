"""Tests for source-bound historical proposals. No real records or services needed."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from metamelanoma.astra_november import apply_old
from metamelanoma.astra_queue import ASTRA
from metamelanoma.complementary_amendments import _get


class NovemberOverlayTests(unittest.TestCase):
    def setUp(self):
        self.record = {
            "stage": "R3", "pmid": "101", "source_sha256": "sha",
            "arms": [{"id": "a1", "population_id": "p", "root_id": "n1",
                      "nodes": [{"id": "n1", "kind": "class", "name": "IL2", "dose": "NA",
                                 "route": "NA", "schedule": "NA", "children": []}],
                      "evidence": ["old"]}],
            "populations": [{"id": "p", "parent_id": "NA"}],
            "sample_sizes": [{"id": "ss", "count_purpose": "treated", "n": 41,
                              "result_id": "NA", "arm_id": "a1", "population_id": "p",
                              "component_ids": []}],
            "survival": [{"id": "s", "endpoint": "OS", "population_id": "p", "arm_id": "a1",
                          "kind": "survival_probability", "time": 6, "time_unit": "months",
                          "estimate": "NA", "ci_level": 95, "ci_lower": "NA", "ci_upper": "NA",
                          "unit": "percent", "evidence": ["old"], "analysis_n": 94,
                          "display_n": {"status": "reported", "count_purpose": "outcome_analysis",
                                        "count_ids": [], "n": 94}}],
            "binary": [], "effects": []
        }
        self.quote = "Combination treatment. OS was 0.97, 95%CI (0.78, 0.99)."
        self.proposals = []
        self.packet = {
            "targets": [{"record_id": "record", "record": deepcopy(self.record), "stage": "R3",
                         "source_span_ids": ["original"], "source_sha256": "sha"}],
            "source_documents": [{"stage": "R3", "source_sha256": "sha", "span_ids": ["original"]}],
            "source_catalog": {"spans": [{"span_id": "original", "text": self.quote}]}
        }
        files = {"review": {"validation": {"accepted_findings": self.proposals}}, "packet": self.packet}
        mock = patch("metamelanoma.astra_november._load", side_effect=files.__getitem__)
        mock.start()
        self.addCleanup(mock.stop)

    def make_item(self, path, new, action="claude", judgment="Claude — Use the proposed change."):
        j = len(self.proposals)
        key = "f" + str(j)
        section = path.split("/")[1]
        self.proposals.append({
            "id": key, "value_json": json.dumps(new),
            "expected_value_json": json.dumps(_get(self.record, path)),
            "target": {"source_sha256": "sha", "stage": "R3", "section": section, "field_path": path,
                       "record_id": "record", "row_id": self.record[section][0]["id"]},
            "evidence": [{"span_id": "original", "quote": self.quote}]
        })
        return j + 1, {
            "Claude field and source location": f"review#/validation/accepted_findings/{j} | citation text",
            "ChatGPT field and source location": f"packet#/targets/0/record{path} | citation text",
            "Source record in metaMelanomaTrials": "review", "Finding ID": "r/" + key,
            ASTRA: judgment, "Stage": "R3", "PMID": "101"
        }, action

    def test_patch_is_local_and_transactional(self):
        original = deepcopy(self.record)
        work = [self.make_item("/arms/0/nodes/0/name", "interleukin-2"),
                self.make_item("/arms/0/nodes/0/children", ["missing"]),
                self.make_item("/survival/0/arm_id", "unknown"),
                self.make_item("/survival/0/population_id", "other", "human", "Uncertain")]
        updated, applied = apply_old(self.record, work)
        self.assertEqual(self.record, original)
        self.assertFalse(applied[1].startswith("human|"))
        self.assertTrue(all(applied[i].startswith("human|") for i in (2, 3, 4)))
        self.assertEqual(updated["arms"][0]["nodes"][0]["name"], "interleukin-2")
        self.assertEqual(updated["arms"][0]["nodes"][0]["children"], [])
        self.assertEqual(updated["survival"], original["survival"])

    def test_stale_or_cross_stage_proposals_keep_gpt(self):
        item = self.make_item("/arms/0/nodes/0/name", "interleukin-2")
        self.packet["source_documents"][0]["stage"] = "R2"
        updated, applied = apply_old(self.record, [item])
        self.assertEqual(updated, self.record)
        self.assertTrue(applied[1].startswith("human|"))
        self.packet["source_documents"][0]["stage"] = "R3"
        self.proposals[0]["expected_value_json"] = '"stale field"'
        updated, applied = apply_old(self.record, [item])
        self.assertEqual(updated, self.record)
        self.assertTrue(applied[1].startswith("human|"))

    def test_joint_denominator_and_display(self):
        fallback = {"n": 41, "count_ids": ["ss"], "status": "fallback", "count_purpose": "treated"}
        items = [self.make_item("/survival/0/display_n", fallback, "both",
                                "Both — Keep the treated count as a fallback."),
                 self.make_item("/survival/0/analysis_n", 41, "both",
                                "Both — Preserve the cohort-specific treated N as fallback only.")]
        updated, applied = apply_old(self.record, items)
        self.assertFalse(any(v.startswith("human|") for v in applied.values()))
        self.assertEqual(updated["survival"][0]["analysis_n"], "NA")
        self.assertEqual(updated["survival"][0]["display_n"], fallback)
        updated, applied = apply_old(self.record, items[:1])
        self.assertTrue(applied[1].startswith("human|"))
        self.assertEqual(updated, self.record)

    def test_exact_conversion_requires_matching_source(self):
        item = self.make_item("/survival/0/unit", "NA", "neither",
                              "Neither — Convert OS 0.97 to 97% with CI 78–99% before assigning percent units.")
        updated, applied = apply_old(self.record, [item])
        self.assertFalse(applied[1].startswith("human|"))
        result = updated["survival"][0]
        self.assertEqual((result["estimate"], result["ci_lower"], result["ci_upper"]), (97, 78, 99))
        item[1][ASTRA] = item[1][ASTRA].replace("78–99", "78–98")
        updated, applied = apply_old(self.record, [item])
        self.assertEqual(updated, self.record)
        self.assertTrue(applied[1].startswith("human|"))
