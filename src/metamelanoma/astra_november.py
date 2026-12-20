"""Astra-directed November display overlay. Never edit the original reviews.

November Claude reviewed the GPT record. Its suggestions are sparse JSON
pointers, including proposals that the original reviewer could not encode.
Replay only a same-stage, source-bound proposal at its recorded target.
"""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
import re

from . import complementary_contract as cc
from . import quantitative as q
from .astra_queue import classify, decision
from .complementary_amendments import _get, _parts, _put

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ("effects", "survival", "binary")
MISSING = {"count_ids": [], "count_purpose": "NA", "n": "NA", "status": "missing"}


class Hold(ValueError):
    """Retain ChatGPT until a reviewer supplies a safe structured answer."""


@lru_cache(maxsize=4)
def _load(relative):
    path = (ROOT / relative).resolve()
    if not path.is_relative_to(ROOT / "data/current/complementary") or path.suffix != ".json":
        raise Hold("The stored review path is outside the November record collection.")
    return json.loads(path.read_bytes())


def _proposal(record, row):
    loc = row["Claude field and source location"].partition(" |")[0]
    filename, _, index = loc.partition("#")
    if filename != row["Source record in metaMelanomaTrials"] or not index.startswith("/validation/"):
        raise Hold("The historical review reference is incomplete.")
    proposal = _get(_load(filename), index)
    ref = proposal["target"]
    if (str(record["pmid"]) != str(row["PMID"]) or record["stage"] != row["Stage"]
            or row["Stage"] != ref["stage"] or ref["source_sha256"] != record["source_sha256"]
            or row["Finding ID"].rsplit("/", 1)[-1] != proposal["id"]):
        raise Hold("The proposal points to a different report, source version or stage.")
    filename, _, target_path = row["ChatGPT field and source location"].partition(" |")[0].partition("#")
    packet = _load(filename)
    prefix, _, path = target_path.partition("/record")
    target = _get(packet, prefix)
    if (target["record_id"] != ref["record_id"] or ref["field_path"] != path
            or target["source_sha256"] != ref["source_sha256"] or target["stage"] != record["stage"]):
        raise Hold("The two historical extraction paths do not identify the same field.")
    if ref["section"] not in cc.SECTIONS or ref["section"] == "decision":
        raise Hold("No independent extraction field was identified.")
    current = _get(record, path)
    if current != cc._load_json(proposal["expected_value_json"]) or current != _get(target["record"], path):
        raise Hold("The website field differs from the original review target.")
    # A single review packet may carry both the abstract and the full text.
    # Restrict each correction to its own original evidence, even when both
    # stages were reviewed together.
    verified = {identifier for d in packet["source_documents"]
                if d["stage"] == record["stage"] and d["source_sha256"] == ref["source_sha256"]
                for identifier in d["span_ids"]}
    spans = set(target["source_span_ids"]) & verified
    proof = proposal["evidence"]
    if not proof or not {e["span_id"] for e in proof} <= spans:
        raise Hold("The source for the proposed clinical change belongs to a different record.")
    try:
        cc._proof(proposal, {s["span_id"]: s for s in packet["source_catalog"]["spans"]})
    except ValueError as exc:
        raise Hold("Confirm the clinical change against the original report.") from exc
    return proposal, current, cc._load_json(proposal["value_json"]), spans


def _check_tree(arm):
    nodes = {x["id"]: x for x in arm["nodes"]}
    if len(nodes) != len(arm["nodes"]):
        raise Hold("The regimen contains repeated component identifiers.")
    seen = set()
    stack = [arm["root_id"]]
    while stack:
        key = stack.pop()
        if key in seen or key not in nodes:
            raise Hold("The regimen has a disconnected, repeated or circular component.")
        seen.add(key)
        node = nodes[key]
        children = node["children"]
        if (node["kind"] in {"AND", "OR", "SEQUENTIAL"}) != bool(children):
            raise Hold("The treatment sequence or combination is incomplete.")
        stack.extend(children)
    if seen != set(nodes):
        raise Hold("The treatment change would leave isolated components.")


def _check_display(record, result, value):
    if not isinstance(value, dict):
        raise Hold("The proposed denominator lacks an explicit role and population.")
    n = value.get("n")
    if n == "NA" and value.get("status") in {"missing", "not_reported"}:
        return deepcopy(MISSING)
    if not q._integer(n) or not n or value.get("status") not in {"reported", "fallback", "derived_arm_sum"}:
        raise Hold("A labeled outcome count or fallback count is required.")
    known = {x["id"]: x for x in record["sample_sizes"]}
    ids = value.get("count_ids", [])
    if not ids or len(set(ids)) != len(ids) or not set(ids) <= set(known):
        raise Hold("The proposed denominator is missing a unique link to the patient counts.")
    counts = [known[k] for k in ids]
    if (any(not q._integer(x["n"]) for x in counts)
            or any(x["count_purpose"] != value.get("count_purpose") for x in counts)
            or any(x["result_id"] not in {"NA", result["id"]} for x in counts)
            or (sum(x["n"] for x in counts) != n if value["status"] == "derived_arm_sum"
                else any(x["n"] != n for x in counts))):
        raise Hold("The proposed display count disagrees with its linked analysis population.")
    return value


def _check_row(record, section, row):
    refs = {"population_id": "populations", "parent_id": "populations", "arm_id": "arms",
            "intervention_arm_id": "arms", "reference_arm_id": "arms"}
    for field, dest in refs.items():
        if row.get(field, "NA") != "NA" and not any(x["id"] == row[field] for x in record[dest]):
            raise Hold("The proposed population or treatment arm is missing from this report.")
    if section == "populations":
        parents = {x["id"]: x["parent_id"] for x in record[section]}
        key, seen = row["id"], set()
        while key != "NA":
            if key in seen:
                raise Hold("The population hierarchy would be circular.")
            seen.add(key)
            key = parents[key]
    if section == "arms":
        _check_tree(row)
    if section == "sample_sizes":
        result_ids = {x["id"] for k in RESULTS for x in record[k]}
        if row["result_id"] not in result_ids | {"NA"}:
            raise Hold("The patient count would point to a missing result.")
        ids = {x["id"] for x in record["sample_sizes"]} - {row["id"]}
        if not set(row["component_ids"]) <= ids:
            raise Hold("The proposed count has a missing or self-referencing component.")
    if section == "binary":
        a, b, pct = row["numerator"], row["denominator"], row["percentage"]
        if q._integer(a) and q._integer(b) and (
                b <= 0 or a > b or q._num(pct) and abs(100 * a / b - pct) > 0.500001):
            raise Hold("Check the rate against the proposed event count and denominator.")
    if section in RESULTS:
        low, est, high = row["ci_lower"], row.get("estimate", row.get("percentage")), row["ci_upper"]
        if (q._num(low) and q._num(high)
                and (low > high or q._num(est) and not low <= est <= high)):
            raise Hold("Check the proposed estimate and confidence limits together.")


def _clinical(proposal, record, old, new, parent, span_ids):
    """Validate replacements, including corrections stored as additions to an existing row."""
    path = proposal["target"]["field_path"]
    parts = _parts(path)
    if new is None:
        raise Hold("The proposed clinical interpretation has no structured replacement.")
    if new == old:
        raise Hold("The proposed interpretation changes the clinical meaning but repeats the old field.")
    # The November contract expects additions to empty fields. A proposal
    # explicitly chosen by Astra may instead correct a fully identified row.
    _, spec, exists, append = cc._field(
        {"record": record, "stage": record["stage"]}, {**proposal, "action": "addition"})
    if not exists or append:
        raise Hold("The proposal does not identify an existing field.")
    new = cc._normalize(new, spec, path)
    if isinstance(old, dict) and isinstance(new, dict):
        if old.get("id") != new.get("id"):
            raise Hold("The proposal would replace the identity of a clinical result.")
        if set(new) - set(old):
            raise Hold("The proposal uses fields outside this record’s schema.")
        new = {**deepcopy(old), **new}
        if not set(new.get("evidence", [])) <= span_ids:
            raise Hold("The proposed change refers to another report’s evidence.")
    scientific = cc._clinical_value(new, spec)
    q._shape(scientific, spec)
    if parts[-1] in {"unit", "time_unit"} and any(q._num(parent.get(k)) for k in (
            ("estimate", "ci_lower", "ci_upper") if parts[-1] == "unit" else ("time", "assessment_time"))):
        raise Hold("Changing the unit alone would relabel an existing numerical result.")
    if isinstance(scientific, dict):
        scientific = {k: v for k, v in scientific.items() if v != old.get(k)}
    try:
        cc._numeric_proof(scientific, spec, proposal["evidence"], new if isinstance(new, dict) else parent, path)
    except ValueError as exc:
        raise Hold("Verify the proposed number, unit and patient group against the original result.") from exc
    return new


def _percent(row, proposal, judgment):
    """Only literal proportions, exactly matching Astra's percentage and CI."""
    stated = re.search(r"\b(0\.\d+)(?: and normalize)? to (\d+)%(?: with CI (\d+)–(\d+)%)?", judgment)
    if not stated or row.get("kind") != "survival_probability" or row.get("estimate") != "NA":
        raise Hold("Confirm the original proportion and its percentage conversion together.")
    if row.get("ci_lower") != "NA" or row.get("ci_upper") != "NA":
        raise Hold("Resolve the confidence limits before converting the reported proportion.")
    original, est, low, high = stated.groups()
    numbers = [int(est)] + ([int(low), int(high)] if low else [])
    values = [f"{v/100:.2f}" for v in numbers]
    if values[0] != original or not any(
            re.search(r"(?<![\d.])" + r"\D*(?:95%CI\D*)?".join(map(re.escape, values))
                      + r"(?!\d)", evidence["quote"]) for evidence in proposal["evidence"]):
        raise Hold("Check the source probability and limits before converting to percent.")
    row.update(unit="percent", estimate=numbers[0])
    if low:
        if row.get("ci_level") != 95:
            raise Hold("The reported confidence level differs from the saved estimate.")
        row.update(ci_lower=numbers[1], ci_upper=numbers[2])


def _apply(record, original, source_row, action, paired):
    proposal, old, new, spans = _proposal(original, source_row)
    ref = proposal["target"]
    section, path = ref["section"], ref["field_path"]
    parts = _parts(path)
    row_path = "/" + "/".join(parts[:2] if section in cc.ARRAY_SECTIONS else parts[:1])
    row = _get(record, row_path)
    if section in cc.ARRAY_SECTIONS and (not isinstance(row, dict) or ref["row_id"] != row.get("id")):
        raise Hold("The proposal identifies a different row in the extraction.")
    if _get(record, path) != old:
        raise Hold("More than one correction would change this field.")
    judgment = decision(source_row)
    if (action in {"both", "neither"} and section == "survival" and parts[-1] == "unit" and
            ("normalize to" in judgment or "before assigning percent units" in judgment)):
        _percent(row, proposal, judgment)
        _check_row(record, section, row)
        return "Converted the source proportions to the adjudicated percentages."
    if action == "neither" and parts[-1] == "display_n" and "Leave response N unspecified" in judgment:
        if q._integer(row.get("denominator")):
            raise Hold("Reconcile the response denominator with the stated treatment cohort first.")
        row["display_n"] = deepcopy(MISSING)
        return "Preserved the treated cohort count separately from the missing response denominator."
    if action == "neither" and parts[-1] == "count_purpose" and "Enrollment purpose is unspecified" in judgment:
        row["count_purpose"] = "NA"
        return "Retained the cohort size without assuming its purpose."
    if action == "both" and old == new and old is not None:
        return "Both reviewers retain the same field with Astra’s interpretation."
    if action == "both" and parts[-1] == "analysis_n" and "treated N as fallback only" in decision(source_row):
        if not paired or paired[2] != "both":
            raise Hold("The outcome count needs its corresponding treatment cohort.")
        _, _, fallback, _ = _proposal(original, paired[1])
        if fallback.get("status") != "fallback" or fallback.get("n") != new:
            raise Hold("The proposed treatment count disagrees with its corresponding fallback.")
        _check_display(record, row, fallback)
        row["analysis_n"] = "NA"
        return "Removed an imputed analysis N. Retained the treatment count as a labeled fallback."
    if action == "both" and parts[-1] not in {"display_n", "schedule", "endpoint_definition",
                                               "response_criteria", "model"}:
        raise Hold("Preserving both interpretations requires distinct clinical fields.")
    if action not in {"claude", "both"}:
        raise Hold("Neither saved value implements Astra’s correction. Confirm a replacement.")
    if parts[-1] == "display_n":
        if old == new or old is None:
            raise Hold("Confirm the actual analysis count separately from its display fallback.")
        new = _check_display(record, row, new)
        reported = row.get("analysis_n", row.get("denominator"))
        if q._integer(reported) and (new["status"] != "reported" or new["n"] != reported):
            raise Hold("The display denominator and the explicit outcome count need a joint decision.")
    elif parts[-1] == "estimate" and isinstance(new, dict) and new.get("reported_unit") and (
            row.get("unit") == "months" and row.get("kind") == "median"
            and row.get("ci_level") == new.get("reported_ci_level")
            and all(q._num(row.get(k)) and q._num(new.get("reported_" + k))
                    and q.months(new["reported_" + k], new["reported_unit"]) == row[k]
                    for k in ("estimate", "ci_lower", "ci_upper"))):
        return "Confirmed the reported duration and limits match the stored conversion to months."
    elif (len(parts) == 5 and parts[0] == "arms" and parts[2] == "operator_administration"
          and parts[-1] == "schedule" and isinstance(new, str) and new.strip()):
        pass
    else:
        new = _clinical(proposal, original, old, new, row, spans)
    _put(record, path, new)
    row = _get(record, row_path)
    if parts[-1] in {"time", "assessment_time"} and new == "NA" and not paired:
        row["time_unit"] = "NA"
    if (parts[-1] == "time_unit" and new == "years" and row.get("time") == "NA"
            and "One refers to a year in the source landmark" in judgment
            and any("1-year OS rate" in item["quote"] for item in proposal["evidence"])):
        row["time"] = 1
    if "evidence" in row:
        row["evidence"] = list(dict.fromkeys([*_get(original, row_path).get("evidence", []),
                                               *row["evidence"], *(e["span_id"] for e in proposal["evidence"])]))
    _check_row(record, section, row)
    if parts[-1] in {"analysis_n", "denominator"} and not paired:
        row["display_n"] = (q.select_sample_size(row, record["sample_sizes"], section=section, arms=record["arms"])
                            if q._integer(new) else deepcopy(MISSING))
    return ("Astra retained both with the more specific field." if action == "both"
            else "Applied Claude’s structured proposal to the original field.")


def _path(item):
    return item[1].get("ChatGPT field and source location", "").partition(" |")[0].partition("/record")[2]


def _refresh_linked_fallbacks(original, record, by_path):
    """Recompute just those derived display counts with changed source components."""
    sizes = {x["id"]: x for x in record["sample_sizes"]}
    changed = {x["id"] for x in original["sample_sizes"]
               if any(x[k] != sizes[x["id"]][k] for k in
                      ("n", "count_purpose", "arm_id", "population_id", "result_id"))}
    if not changed:
        return
    for section in RESULTS:
        for i, result in enumerate(record[section]):
            if f"/{section}/{i}/display_n" in by_path:
                continue
            old = result.get("display_n", {})
            if not changed.intersection(old.get("count_ids", [])):
                continue
            result["display_n"] = q.select_sample_size(result, record["sample_sizes"],
                                                       section=section, arms=record["arms"])


def apply_old(original, items):
    """Return a derived GPT record and one disposition per original discrepancy index."""
    record = deepcopy(original)
    applied = {}
    items = list(items)
    by_path = {_path(item): item for item in items}
    if len(by_path) != len(items):
        return record, {i: "human|More than one finding points to the same original field." for i, _, _ in items}
    # Process sample sizes and explicit N before dependent display counts.
    def priority(path):
        if path.startswith("/sample_sizes/"):
            return 0
        return 2 if path.endswith(("/display_n", "/time_unit")) else 1

    for path, (index, row, action) in sorted(by_path.items(), key=lambda x: priority(x[0])):
        if action in {"gpt", "ignore", "human"}:
            applied[index] = ("human|" + classify(row)[1] if action == "human" else
                              "Retained the original ChatGPT field.")
            continue
        trial = deepcopy(record)
        try:
            sibling = {"/analysis_n": "/display_n", "/denominator": "/display_n",
                       "/time": "/time_unit", "/assessment_time": "/time_unit"}
            paired = next((by_path.get(path.rsplit("/", 1)[0] + related)
                           for k, related in sibling.items() if path.endswith(k)), None)
            applied[index] = _apply(trial, original, row, action, paired)
        except Hold as exc:
            applied[index] = "human|" + str(exc)
        except (KeyError, ValueError, IndexError, TypeError, AttributeError, OSError):
            applied[index] = "human|Verify the proposed value and its original clinical field or identifier."
        else:
            record = trial
    _refresh_linked_fallbacks(original, record, by_path)
    return record, applied
