"""Permanent abstract quantitative completion checks shared by R2 producers."""
import math

REVIEW_SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'required': ['outcome_status', 'reason', 'evidence'],
    'properties': {
        'outcome_status': {'type': 'string', 'enum': [
            'reported', 'no_quantitative_outcome_reported', 'not_applicable']},
        'reason': {'type': 'string'},
        'evidence': {'type': 'array', 'items': {'type': 'string'}},
    },
}

INSTRUCTIONS = '''
R2 QUANTITATIVE EXTRACTION. For this reviewer and this report use only the source title and abstract.
Save reported patient counts and every important clinical outcome as structured rows. Include arm- and
population-specific median OS, PFS, RFS and other survival times (including explicitly not reached),
survival probabilities with their time horizons, comparative HR/RR/OR, reported confidence limits and
levels, p values, response and toxicity counts, denominators and percentages. Keep intervention and
reference direction, endpoint, group, analysis population, timepoint, units and literal source passage
IDs with each finding. Record clinical measures outside the standard endpoints in other_outcomes.
Never infer an HR from medians, invent an effect from a single arm, or treat planned or cited results
as outcomes of this report. In quantitative_review give the outcome_status, report-specific reason
and supporting source span IDs. Use reported for an extracted clinical result. For a reviewable
abstract with no own quantitative outcome, give no_quantitative_outcome_reported and explain what
the abstract provides. Sample size alone does not establish a clinical outcome. For an exclusion
where extraction does not apply, give not_applicable and cite the reason. Numerical absence does
not determine eligibility. Each reviewer must complete this assessment independently.
'''


def completion_errors(record, spans, *, eligibility_status=None):
    """Check a single review after its clinical rows have been source-validated.

    Spans map literal IDs to text or span objects. Eligibility-only outputs and
    blank outcome collections cannot be represented as successful extraction
    unless an explicit source-supported absence or inapplicability is supplied.
    """
    if not isinstance(record, dict):
        return ['R2 quantitative record missing']
    review = record.get('quantitative_review')
    if not isinstance(review, dict) or set(review) != set(REVIEW_SCHEMA['required']):
        return ['R2 quantitative outcome assessment missing or malformed']
    for section in ('sample_sizes', 'effects', 'survival', 'binary', 'other_outcomes'):
        if not isinstance(record.get(section), list):
            return ['R2 structured collection missing: ' + section]
    reason = review['reason']
    if not isinstance(reason, str) or reason.strip().lower() in {'', 'na', 'n/a', 'none', 'unknown'}:
        return ['R2 quantitative outcome assessment requires a report-specific reason']

    def source_bound(ids):
        return (isinstance(ids, list) and bool(ids)
                and all(isinstance(i, str) and i in spans and
                        bool(spans[i].get('text') if isinstance(spans[i], dict) else spans[i]) for i in ids)
                and len(ids) == len(set(ids)))

    if not source_bound(review['evidence']):
        return ['R2 quantitative outcome assessment lacks valid source citations']
    outcome_status = review['outcome_status']
    if outcome_status not in REVIEW_SCHEMA['properties']['outcome_status']['enum']:
        return ['R2 quantitative outcome status is unrecognized']
    decision = eligibility_status if eligibility_status is not None else (record.get('decision') or {}).get('status')
    if outcome_status == 'not_applicable' and decision != 'exclude':
        return ['R2 quantitative inapplicability requires an excluded report']

    def outcome_present(section, row):
        if not isinstance(row, dict) or row.get('origin', 'own_report') != 'own_report' or not source_bound(row.get('evidence')):
            return False
        if section == 'survival' and row.get('kind') == 'median' and row.get('median_status') in ('not_reached', 'not_estimable'):
            return True
        return any(type(row.get(f)) in (int, float) and math.isfinite(row[f]) for f in
                   ('estimate', 'percentage', 'numerator', 'ci_lower', 'ci_upper', 'p_value'))

    found = any(outcome_present(section, row) for section in ('effects', 'survival', 'binary', 'other_outcomes')
                for row in record[section])
    if (outcome_status == 'reported') != found:
        return ['R2 outcome assessment conflicts with the source-validated clinical rows']
    return []
