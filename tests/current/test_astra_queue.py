import unittest

from metamelanoma.astra_queue import ASTRA, CLAUDE_STATUS, GPT_STATUS, classify, screening_status


def row(decision, gpt="8", claude="7", **extra):
    return {ASTRA: decision, "ChatGPT": gpt, "Claude": claude, "Review step": "Extraction", **extra}


class AstraQueueTests(unittest.TestCase):
    def test_screening_and_field_are_independent(self):
        screen = row("Unclear — trial status unverified.", **{
            "Review step": "Screening", GPT_STATUS: "retain", CLAUDE_STATUS: "exclude"})
        self.assertEqual(classify(screen)[0], "human")
        self.assertEqual(screening_status(screen), "retain")
        screen[ASTRA] = "Exclude (no eligible treatment) — Clinical causality is uncertain."
        self.assertEqual(classify(screen)[0], "claude")
        self.assertEqual(screening_status(screen), "exclude")
        separate = row("ChatGPT — Retain this count. R2 eligibility remains unclear. [Rule-assisted]")
        self.assertEqual(classify(separate)[0], "gpt")

    def test_ignores_evidence_only(self):
        for field in ["R3 · Supporting excerpt", "R2 · /binary/2/evidence/0", "Citation mismatch"]:
            item = row("Unclear", "a", "b", **{"Discrepancy location": field})
            self.assertEqual(classify(item)[0], "ignore", field)
        self.assertEqual(classify(row("Only supporting excerpts differ."))[0], "ignore")
        disputed = row("Unresolved — The excerpt does not establish the denominator. Verify the count.")
        self.assertEqual(classify(disputed)[0], "human")

    def test_precision_with_limits(self):
        for a, b in [("1.20", "1.2"), ("7.3 months", "7.31 months")]:
            self.assertEqual(classify(row("Unclear", a, b))[0], "ignore")
        for a, b in [("1.00", "0.999"), ("<0.05", "0.05"), (".0499", ".05"),
                     ("1.2 months", "1.2 years")]:
            self.assertEqual(classify(row("Unclear", a, b))[0], "human")
        self.assertEqual(classify(row("Unclear", "500", "500.1",
                                       **{"Discrepancy location": "Patient count"}))[0], "human")
        self.assertEqual(classify(row("Claude — Preserve as a rounding discrepancy.",
                                       "31.5 percent", "31.6 percent"))[0], "ignore")
        self.assertEqual(classify(row("Claude — 78.3% vs 78.2%. Leave count unresolved.",
                                       "311", "NA"))[0], "human")

    def test_uncertainty_and_resolved_omission(self):
        for judgment in ["Keep as a candidate count only", "Keep Claude’s numerator 3 provisional",
                         "Possible duplicate", "Leave denominator unconfirmed",
                         "ChatGPT — Printed estimate outside the 95% CI.",
                         "Both — Flag the numerical inconsistency.",
                         "Keep six deaths. Flag the printed 27% and preserve attribution.",
                         "Leave cutoff blank. 4/12 calculates to 33.3%, versus 30% printed."]:
            self.assertEqual(classify(row(judgment))[0], "human", judgment)
        for judgment in ["Leave cutoff blank.", "Keep follow-up separately", "Leave unreported"]:
            self.assertEqual(classify(row(judgment))[0], "neither", judgment)
        self.assertEqual(classify(row("Claude — Use the table. Flag the conflicting abstract."))[0],
                         "claude")
        self.assertEqual(classify(row("Both — Retain the arm-specific results."))[0], "both")
        self.assertEqual(classify(row("Mark the count as derived"))[0], "custom")
