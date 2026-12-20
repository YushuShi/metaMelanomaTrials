"""Route the frozen Astra discrepancy file without modifying reviewer records.

The route is for this disputed field only. It is not a vote on an entire paper.
'ignore' drops a cosmetic discrepancy from adjudication and keeps the original
scientific record. 'human' retains the exact ChatGPT field provisionally, even
if blank. 'neither' leaves the field unreported. 'custom' requires an explicit
structured correction before a new value may be used.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
import unicodedata

ASTRA = "GPT-6.3 Astra Ultra decision"
GPT_STATUS = "ChatGPT decision (screening rows)"
CLAUDE_STATUS = "Claude decision or proposal (screening rows)"
_NOTES = re.compile(r" (?:For audit only if the proposed R[23] exclusion stands\.|R[23] eligibility remains unclear\.|\[(?:Direct review|Rule-assisted)\])")
_REFERENCE_ONLY = re.compile(
    r"(?:^|[·—:/|.]\s*)(?:(?:source|evidence|supporting)[ _])?"
    r"(?:evidence|excerpts?|passages?|citations?|quotations?|quotes?|span ids?|"
    r"source[ _]text|supporting[ _]text|evidence links?|block ids?)"
    r"(?:\s+(?:only|mismatch|discrepancy))?"
    r"(?:[. /_]\d+|\[\d+\])?\s*$",re.I)
_PURE_TEXT = re.compile(
    r"\b(?:only (?:the )?(?:supporting |source )?(?:excerpts?|passages?|citations?|quotations?|quotes?) differ|"
    r"(?:quotation|excerpt|citation|supporting passage|supporting text|source span)[- ]only|"
    r"(?:different|differing) (?:supporting |source )?(?:excerpts?|passages?|citations?|quotes?)"
    r"(?: only| for the same (?:value|result))|"
    r"same (?:clinical )?(?:value|result)[, ]+(?:but )?different (?:supporting |source )?"
    r"(?:excerpts?|citations?|quotes?))\b",re.I)
_NUMERIC = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d+)?|\.\d+))\s*(%|percent|months?|years?|weeks?|days?|hr|rr|or)?\s*$",re.I)
_CONFLICT = re.compile(
    r"\b(?:conflict(?:s|ing)?|inconsisten(?:t|cy|cies)|discrepanc(?:y|ies)|disagreement|contradict(?:ory|s)?|"
    r"incompatible (?:printed|pair)|hold (?:the (?:rate|effect|estimate)|it from analysis)|"
    r"differing confidence limits|calculated[, )]+(?:versus )?\d+(?:\.\d+)?% printed|"
    r"versus \d+(?:\.\d+)?% printed|whereas [^.]{0,40}calculates|flag the printed \d+(?:\.\d+)?(?=%)|"
    r"check patient overlap|uncertain coding direction|(?:remains?|is) (?:uncertain|unconfirmed)|"
    r"median label uncertain|confirm endpoint and population before combining|"
    r"typographical error|outside (?:the )?(?:printed |reported )?(?:95% )?(?:ci|interval)|"
    r"remain[s]? unresolved|leave [^.]{0,65} unresolved|verify (?:the )?(?:outcome link|direction)|"
    r"avoid silently inverting|flag the subgroup sum)\b",re.I)
_HOLD = re.compile(
    r"^(?:Unclear|Uncertain|Unresolved|Hold|Possible duplicate|Keep separate pending review|"
    r"Leave [^—]+ unconfirmed|Keep as a candidate|Keep [^—]{1,120} provisional(?:ly)?|"
    r"Keep [^—]{0,120}as a (?:candidate|proposed calculation))\b",re.I)
_MISSING = {"","na","n/a","unreported","not recorded for this field","no matching structured entry for this scope",
            "no matching extraction for this scope","not reported","field not recorded"}

def decision(row):
    """Strip assembler suffixes so a disputed eligibility vote cannot change other fields."""
    return _NOTES.sub("",row.get(ASTRA) or "").strip()

def _canon(x):
    return " ".join(unicodedata.normalize("NFC",str(x or "")).split()).casefold().replace("−","-")

def _rounded(a,b,location):
    """Only plain, like-unit numbers. Never match opposite bounds or different counts."""
    x,y=_NUMERIC.fullmatch(a),_NUMERIC.fullmatch(b)
    if not x or not y or (x[2] or "").replace("percent","%")!=(y[2] or "").replace("percent","%"):
        return False
    try:
        p,q=Decimal(x[1]),Decimal(y[1])
        if p==q:return True
        if not p or not q or p.as_tuple().exponent==q.as_tuple().exponent:return False
        # Never round patient counts, cross typical nulls or change significance.
        if re.search(r"\b(?:counts?|numerator|denominator|patients?|enrolled|n)\b",location,re.I):
            return False
        if (p-1)*(q-1)<=0 or p*q<0 or min(p,q)<=Decimal(".05")<=max(p,q):return False
        coarse,fine=sorted((p,q),key=lambda v:v.as_tuple().exponent,reverse=True)
        return (abs(p-q)<=max(abs(p),abs(q))*Decimal(".01")
                and fine.quantize(Decimal(1).scaleb(coarse.as_tuple().exponent),rounding=ROUND_HALF_UP)==coarse)
    except InvalidOperation:
        return False

def _screening(row,d):
    status=d.partition(" ")[0].lower().rstrip(":,.")
    # Clinical caveats such as uncertain safety causality do not undo an
    # explicit eligibility decision.
    if status not in {"retain","exclude"}:
        return "human","Resolve eligibility from the stage-specific source."
    g,c=(_canon(row.get(k)) for k in (GPT_STATUS,CLAUDE_STATUS))
    if status==g==c:return "custom","Use the adjudicated explanation for the shared status."
    if status==g:return "gpt","The eligibility decision agrees with ChatGPT."
    if status==c:return "claude","The eligibility decision agrees with Claude."
    return "custom","Use Astra’s explicit eligibility decision."

def screening_status(row):
    """Effective status for screening rows. An open issue keeps the original GPT vote."""
    d=decision(row)
    if _screening(row,d)[0]=="human":return _canon(row.get(GPT_STATUS))
    return d.split()[0].lower().rstrip(":,.")

def _present(row):
    a,b=(_canon(row.get(k)) not in _MISSING for k in ("ChatGPT","Claude"))
    if a!=b:return "gpt" if a else "claude"
    return "custom"

def classify(row):
    """Return a machine route plus a short reviewer-facing explanation."""
    d=decision(row)
    if row.get("Review step")=="Screening":return _screening(row,d)
    loc=row.get("Discrepancy location") or ""
    a,b=(_canon(row.get(k)) for k in ("ChatGPT","Claude"))
    if _REFERENCE_ONLY.search(loc) or _REFERENCE_ONLY.search(row.get("Category") or "") or _PURE_TEXT.search(d):
        return "ignore","Only the supporting excerpt or citation differs."
    if not d:return "human","The adjudication is missing."
    # Quotations can contain clinical terms or caveats unrelated to the judgment.
    text=re.sub("“[^”]*”","",d)
    if (re.search(r"\brounding (?:discrepancy|difference)\b",text,re.I)
            and not _CONFLICT.search(re.sub(r"rounding discrepancy","",text,flags=re.I))
            and _NUMERIC.fullmatch(a) and _NUMERIC.fullmatch(b)
            and (a.endswith(("%","percent")) and b.endswith(("%","percent")))
            and abs(Decimal(_NUMERIC.fullmatch(a)[1])-Decimal(_NUMERIC.fullmatch(b)[1]))<=Decimal(".1")):
        return "ignore","Astra identified a rounding difference in the reported percentage."
    if (_CONFLICT.search(text) and not re.search(r"\b(?:conflicting abstract|abstract conflicts)\b",text,re.I)):
        return "human","Resolve a substantive conflict in the reported value, interpretation or comparison."
    if (a==b or _rounded(a,b,loc)) and row.get("Category") not in {"Possible scope match","Interpretation or source check","Unmatched scope"}:
        return "ignore","The recorded values are identical or differ only in display precision."
    if d.startswith("Possible duplicate"):
        return "human","Check whether the two observations represent the same patients, arms and time point."
    if d.startswith("Keep as a candidate count"):
        return "human","Confirm which patient group this count describes and its purpose."
    if d.startswith("Leave ") and " unconfirmed" in d:
        return "human","Check the proposed field against the patient group, analysis or date in the source."
    if d.startswith("Unresolved") and "Source validation" in d:
        return "human","Verify the reported number, its role and its units against the source."
    if d.startswith("Keep ") and " provisional" in text:
        return "human","Confirm the provisional result for the reported group and endpoint."
    if _HOLD.search(text):
        return "human","Resolve the disputed field or its population, treatment or time point."
    if d.startswith(("Leave unreported","Leave cutoff blank","Keep follow-up separately",
                     "Keep the date range as context","Leave the RFS time point unspecified")) or (
                     "as a statistic label, separate from the measurement unit" in d):
        return "neither","Leave this field unreported. Preserve the original source context."
    if d.startswith(("Keep separate —","Keep the individual observation only")) or "Confirm group and timing before use" in d:
        return "human","Verify the clinical event, group and timing before using the result."
    if d.startswith("Keep once"):
        return "gpt","Use one copy of the shared result."
    if d.startswith(("Keep the denominator separate","Keep one case","Keep grade 3 CNS toxicity")):
        return _present(row),"Retain the stated observation only."
    if d.startswith("Mark the count as derived"):
        return "custom","Keep the derivation label and the original reported rate."
    for name,route in (("ChatGPT","gpt"),("Claude","claude")):
        if d.startswith((name+" —","Keep "+name+"’s ","Retain "+name+"’s ")):
            return route,"Use the adjudicated reviewer field."
    if d.startswith("Both —"):return "both","Keep distinct supported results and avoid duplicate credit."
    if d.startswith("Neither —"):return "neither","Neither recorded value was accepted."
    if d.startswith(("Keep ","Use ","Same ")):return "custom","Apply the explicit correction in Astra’s decision."
    return "human","Verify the unrecognized adjudication before changing the result."
