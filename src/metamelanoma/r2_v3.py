"""December R2 contract. Preserve observed treatment names for later synthesis."""
import re
from hashlib import sha256

from . import r2_v2

VERSION = 'melanoma-r2-v3.1'
INITIAL_VERSION = 'melanoma-r2-v3'
DECEMBER_PROMPT_SHA256 = '1bab9280f02833b76ad171aa8d4479dbf94eb006ba130e9a766ae01b43466a8c'
NAME_ROLES = ('product', 'generic', 'brand', 'development_code', 'alias', 'unspecified')
DECEMBER_REGIMENS = """REGIMENS: Resolve A/B/C/D and factorial pooled groups to actual drugs using the source. Each arm has a rooted node graph: drug/class/control leaves; AND=concurrent, OR=alternatives, SEQUENTIAL=ordered treatment. (A+B) followed by A is SEQUENTIAL(AND(A,B),A), with separate nodes when a drug recurs. A or B is never A+B. Preserve exact reported product names and codes; keep source-defined alias expansions in the supporting evidence. Inspect parentheses before dropping abbreviations/trial-name annotations; they may contain the actual drugs. Component-node names retain the exact drug, product or control wording. Preserve source role and timing context in arm labels and supporting spans; keep study-design words out of component names and administration in the separate fields. Preserve dose/route/schedule in separate fields; only use dose to distinguish otherwise identical groups. For 'without Y', include only drugs actually present, never Y. Store complete regimens; add-on display is derived later. Do not invent an unspecified companion drug or class. Non-drug controls: placebo, observation, supportive care; retain their actual type in data. Comparative results must state the correct intervention and reference arm; allocation order alone does not prove direction."""
SOURCE_NAMES = """R2 V3 SOURCE NAMES: For each administered drug, biologic, vaccine, or named therapeutic product, put every source-reported name of that same component in that drug leaf's source_names array. Each entry has role (product, generic, brand, development_code, alias, or unspecified), text copied verbatim including capitalization, and evidence citing the exact source span IDs. Preserve BOTH the product or generic name and the brand name whenever both are printed. Keep development codes, abbreviations and source-defined expansions separately. Use product for a named product or formulation, generic for its nonproprietary name, brand for its proprietary name and unspecified when the role is ambiguous. Only group names when the source identifies them as the same component. Do not assign a companion treatment, class, study name, manufacturer or ex vivo reagent as a drug alias. Never infer a missing name from your knowledge or a catalog. Choose one of the exact reported texts as the drug node's name. Use [] for non-drug nodes; omit missing roles from the list. Keep all source spellings for subsequent synthesis. For graph operators use name=NA."""
_v2_regimens = next(line for line in r2_v2.EXTRACTION_CORE.splitlines() if line.startswith('REGIMENS:'))
INITIAL_EXTRACTION_CORE = r2_v2.EXTRACTION_CORE.replace(_v2_regimens, DECEMBER_REGIMENS + '\n' + SOURCE_NAMES, 1)
INITIAL_EXTRACTION_SHA256 = '3858b1db240a926e2bab0e4fcf1c7970a01c62397d9c5db7021d3cd97f57abc7'
DECEMBER_POPULATION = """POPULATION CLASSIFICATION: Keep source-backed patient population labels and evidence specific to each result and arm. Preserve treatment setting (neoadjuvant/perioperative, adjuvant after complete resection, or unresectable/active metastatic), explicit disease stage/substage and staging edition (separate from trial phase; keep mixed major stages and stage-specific subgroups separate), original melanoma subtype (including acral, mucosal, uveal, unknown primary and mixed), BRAF mutation/variant and scope of negative testing, systemic treatment line specifically for advanced disease (separate prior adjuvant therapy), and pretreatment/baseline lactate dehydrogenase (LDH), including the reported upper-limit-of-normal threshold and units. These are population attributes, not drugs. Attach their supporting spans to the relevant population and arm; distinguish eligibility from actual enrolled and analyzed populations. Keep cross-setting arms and overlapping LDH subgroups explicit. Do not label all melanoma cutaneous, call limited V600-negative testing all-BRAF wild type, infer treatment line from prior adjuvant exposure, substitute on-treatment LDH, or invent intersections of separate marginal subgroups. Preserve a whole-parent attribute only when it applies to every member."""
DECEMBER_TREATMENT_NAMES = """TREATMENT NAME EVIDENCE: Preserve exact complete reported product names, development-code digits, brands, formulation/salt words and source-defined aliases in the raw arm labels and component nodes. Keep both intervention and comparator components, source-backed AND/OR/sequential relationships, separate dose/route/schedule and their supporting spans. A generic IL-2, GM-CSF, interferon alfa, checkpoint class or TIL label does not establish a particular product. Never correct a near-matching development code or infer an agent from a substring. Distinguish active patient treatment from matched placebo, negation, prior treatment/resistance, conditioning, vaccine adjuvants and ex-vivo preparation; preserve that role and timing in the exact arm label and supporting evidence rather than inventing an extra schema field. Keep a modified cellular/vaccine product whole; its manufacturing reagents are not automatically administered drugs. Proposed identities and classes are provisional: the verified registry and evidence-backed manual adjudications are applied deterministically after extraction, without changing raw source wording."""
DECEMBER_MIXTURES = """MELANOMA SUBTYPE MIXTURES: An intentionally mixed population of melanoma subtypes is eligible for the broad melanoma scope; a mixture is not conflicting information and is never by itself a reason to exclude or remain unclear. Preserve its mixed label and any separately reported subtype subgroups. Distinguish that mixture from actual contradictory source descriptions and from other-cancer populations lacking established melanoma enrollment or melanoma-specific results; those require their own source-backed review."""
EXTRACTION_CORE = (INITIAL_EXTRACTION_CORE.replace(DECEMBER_REGIMENS, DECEMBER_POPULATION + '\n' + DECEMBER_REGIMENS)
                   + '\n' + DECEMBER_TREATMENT_NAMES + '\n\n' + DECEMBER_MIXTURES + '\n')
EXTRACTION_SHA256 = '4ec682eeb71ed19d56a7769e4f8be3507f82f6680cd5cb733d2c3326154bc533' 
if sha256(EXTRACTION_CORE.encode()).hexdigest() != EXTRACTION_SHA256:
    raise RuntimeError('The pinned December V3 extraction contract changed')
SCREENING_AND_EXTRACTION = r2_v2.HISTORICAL_PROMPT.removesuffix(r2_v2.EXTRACTION_CORE) + EXTRACTION_CORE


def verify_prompt_core(instructions):
    if (not isinstance(instructions, str) or instructions.count(EXTRACTION_CORE) != 1 or
            instructions.count('REGIMENS:') != 1 or instructions.count('R2 V3 SOURCE NAMES:') != 1 or
            _v2_regimens in instructions):
        raise ValueError('Current R2 requires the December V3 source-name and quantitative contract')
    return EXTRACTION_SHA256


def validate_source_names(node, spans):
    """Check exact case-sensitive, whole source names and graph identity; retain original text."""
    names = node['source_names']
    if node['kind'] != 'drug':
        if names:
            raise ValueError('source_names_on_non_drug')
        return
    if not names or node['name'] not in {entry['text'] for entry in names}:
        raise ValueError('drug_leaf_needs_verbatim_reported_name')
    seen = set()
    for entry in names:
        text, role, ids = entry['text'], entry['role'], entry['evidence']
        if (not text or text != text.strip() or text.upper() in {'NA', 'N/A', 'UNKNOWN'} or
                role not in NAME_ROLES or (text, role) in seen):
            raise ValueError('invalid_or_duplicate_source_name')
        seen.add((text, role))
        if not ids or len(ids) != len(set(ids)) or any(i not in spans for i in ids):
            raise ValueError('source_name_has_missing_or_foreign_evidence')
        cited = [spans[i] for i in ids]
        if any(not s.get('is_target', True) or s.get('planned_only') or
               s.get('document_role') in {'bibliography','references','metadata','protocol','SAP'} for s in cited):
            raise ValueError('source_name_cites_nontarget_evidence')
        literal = (r'(?<!\w)' if re.match(r'\w', text) else '') + re.escape(text)
        if re.match(r'\w', text[-1]):
            literal += r'(?!\w)'
        if not any(re.search(literal, s['text']) for s in cited):
            raise ValueError('source_name_not_literal_in_cited_evidence')
