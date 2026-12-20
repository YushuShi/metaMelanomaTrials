"""Post-extraction checks for readily recognizable abstract outcome omissions."""
import math
import re

from .quantitative import months
from .screening import catalog_for


SURVIVAL_NAMES = {'overall survival': 'OS', 'progression free survival': 'PFS',
    'recurrence free survival': 'RFS', 'relapse free survival': 'RFS', 'disease free survival': 'DFS',
    'event free survival': 'EFS', 'distant metastasis free survival': 'DMFS',
    'disease specific survival': 'DSS', 'duration of response': 'DOR'}
MEDIAN = re.compile(
    r'\bmedian\s+(?P<endpoint>' + '|'.join(sorted(set(SURVIVAL_NAMES.values()))) + '|'
    + '|'.join(name.replace(' ', '[- ]') for name in SURVIVAL_NAMES) +
    r')\b(?:\s+(?:for|in)\s+(?:all|treated|evaluable)\s+patients)?\s*(?:was|of|:|=)?\s*'
    r'(?:(?P<estimate>\d+(?:\.\d+)?)\s*(?P<unit>years?|months?|weeks?|days?)\b'
    r'|(?P<not_reached>not (?:yet )?reached)\b)', re.I)
RATIO = re.compile(
    r'\b(?:(?-i:HR)|hazard ratio(?:\s*\(HR\))?)\s*'
    r'(?:for\s+(?:OS|PFS|overall survival|progression[- ]free survival)\s*)?'
    r'(?:was|of|:|=|,)?\s*(?P<estimate>\d+(?:\.\d+)?|\.\d+)(?!\w)', re.I)
CI_LABEL = r'(?:CI\b|confidence interval(?:\s*\(CI\))?)'
PAIRED_RATIO = re.compile(
    r'\s*\(\s*\d{2,3}%\s*' + CI_LABEL + r'\s*[:,=]?\s*[\d.]+\s*[-–,]\s*[\d.]+'
    r'(?:\s*;\s*p\s*[=<>]\s*[\d.]+)?\s*\)\s+(?:and|versus|vs\.?)\s+'
    r'(?P<phrase>(?P<estimate>\d+(?:\.\d+)?|\.\d+)\s*\(\s*\d{2,3}%\s*' + CI_LABEL +
    r'\s*[:,=]?\s*[\d.]+\s*[-–,]\s*[\d.]+(?:\s*;\s*p\s*[=<>]\s*[\d.]+)?\s*\))', re.I)
RESPONSE = re.compile(
    r'\b(?:ORR|objective response rate|overall response rate)\s*(?:was|of|:|=)?\s*\d+(?:\.\d+)?\s*%', re.I)
SAFETY = re.compile(
    r'\b(?:grade\s*(?:≥\s*3|3\s*[-–/]\s*4)|serious|treatment[- ]related)\s+adverse events?\s+'
    r'(?:occurred in|were (?:reported|observed|seen) in)\s+\d+(?:\.\d+)?\s*(?:%|patients?\b)', re.I)
BACKGROUND = re.compile(r'\b(?:previous(?:ly)?|historical|assum(?:ed|ing)|hypothesi[sz]ed|'
                        r'expected|planned|target(?:ed)?|published literature|earlier studies)\b', re.I)
HEADING = re.compile(r'\b(background|introduction|objectives?|purpose|patients and methods|'
                     r'methods?|results?|findings|conclusions?)\s*:\s*', re.I)


def omission_flags(record, source):
    """Flag candidate gaps for review only. Never change or impute clinical values."""
    if source.get('stage') != 'R2' or (record.get('quantitative_review') or {}).get('outcome_status') == 'not_applicable':
        return []
    rows = [row for section in ('effects', 'survival', 'binary', 'other_outcomes')
            for row in record.get(section, []) if row.get('origin') == 'own_report'
            and (any(type(row.get(key)) in (int, float) for key in ('estimate', 'numerator', 'percentage'))
                 or row.get('median_status') in ('not_reached', 'not_estimable'))]
    # A subgroup median does not account for a different overall-cohort value.
    # The validator converts reported time units to months for storage.
    medians = {}
    for row in rows:
        label = str(row.get('endpoint', '')).casefold().replace('-', ' ')
        if row.get('kind') != 'median' and not label.startswith('median '):
            continue
        label = label.removeprefix('median ').strip()
        endpoint = SURVIVAL_NAMES.get(label, label.upper())
        if row.get('median_status') == 'not_reached':
            value = None
        elif type(row.get('estimate')) in (int, float):
            unit = str(row.get('unit', '')).lower().rstrip('s') + 's'
            value = months(row['estimate'], unit)
            if not isinstance(value, (int, float)):
                continue
        else:
            continue
        for span_id in row.get('evidence', []):
            medians.setdefault((span_id, endpoint), []).append(value)
    # A prognostic hazard ratio is often stored in other_outcomes because it
    # compares patient characteristics rather than assigned treatment arms.
    hazard_estimates = {(span_id, row['estimate']) for row in rows
                        if type(row.get('estimate')) in (int, float)
                        and (row.get('measure') == 'HR' or str(row.get('unit')).casefold() in {'hr','hazard ratio'}
                             or re.search(r'\b(?:hazard ratio|HR)\b', str(row.get('endpoint')), re.I)
                             and not re.search(r'\b(?:p[- ]?value|confidence (?:interval|limit))\b', str(row.get('endpoint')), re.I))
                        for span_id in row.get('evidence', [])}
    checks = (
        ('median_survival', MEDIAN, False),
        ('hazard_ratio', RATIO, False),
        ('objective_response_rate', RESPONSE, any(row.get('endpoint') == 'ORR' for row in rows)),
        ('adverse_event_rate', SAFETY, any(str(row.get('endpoint', '')).startswith('AE_') for row in rows)),
    )
    flags = []
    section = ''
    for span in catalog_for(source)['spans']:
        if not span['is_target'] or span['planned_only']:
            continue
        # A heading can begin midway through one span or continue into the next.
        parts = HEADING.split(span['text'])
        result_text = []
        for i, text in enumerate(parts):
            if i % 2:
                section = text.casefold()
            elif section in ('', 'result', 'results', 'findings', 'conclusion', 'conclusions'):
                result_text.append(text)
        # A semicolon can separate a confidence interval and its p-value.
        for clause in re.split(r'(?<=[.!?])\s+', ' '.join(result_text)):
            if BACKGROUND.search(clause):
                continue
            for name, pattern, found in checks:
                if found:
                    continue
                for match in pattern.finditer(clause):
                    if name == 'hazard_ratio':
                        if re.match(r'\s*(?:bpm|beats? per minute)\b', clause[match.end():], re.I):
                            continue
                        following = PAIRED_RATIO.match(clause, match.end())
                        if following and (span['span_id'], float(following['estimate'])) not in hazard_estimates:
                            flags.append({'code':'possible_unextracted_quantitative_outcome', 'family':name,
                                          'span_id':span['span_id'], 'source_excerpt':following['phrase']})
                        if (span['span_id'], float(match['estimate'])) in hazard_estimates:
                            continue
                    if name == 'median_survival':
                        label = match['endpoint'].casefold().replace('-', ' ')
                        saved = medians.get((span['span_id'], SURVIVAL_NAMES.get(label, label.upper())), [])
                        value = (months(float(match['estimate']), match['unit'].lower().rstrip('s') + 's')
                                 if match['estimate'] else None)
                        if ((value is None and None in saved) or
                                any(v is not None and value is not None and math.isclose(v, value) for v in saved)):
                            continue
                    flags.append({'code': 'possible_unextracted_quantitative_outcome', 'family': name,
                                  'span_id': span['span_id'], 'source_excerpt': match.group()})
    return flags
