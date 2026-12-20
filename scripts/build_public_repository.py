"""Build an explicit, credential-free Git checkout; never upload or delete evidence."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parents[1]
TREES = ('src', 'config', 'scripts', 'tests/current', 'website/scripts', 'website/tests', 'website/config')
DOCS = ('TREATMENT_MAP.md', 'TREATMENT_NORMALIZATION.md', 'TREATMENT_CATALOG.md',
        'advanced_filters.md', 'CONFERENCE_SOURCE_COVERAGE.md', 'PREPRINT_SOURCE_COVERAGE.md')
PATTERNS = {
    'key_literal': rb'\b(?:sk-(?:proj-|ant-|svcacct-)?[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})',
    'private_key': rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----',
    'signed_access_url': rb'(?i)(?:X-Amz-Signature|X-Amz-Credential|X-Goog-Signature|access_token)=',
    'local_identifier': (rb'(?i)(?:/users/[^/ \n]+/(?:library|documents|desktop|\.cache)/'
                         rb'|/var/folders/[a-z0-9]{2}/[a-z0-9]+/T/|@med\.cornell\.edu)'),
    'private_account_identifier': rb'cu\.wcm\.its\.[A-Za-z0-9]+',
}


def sha(path):
    hasher = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            hasher.update(chunk)
    return hasher.hexdigest()


def inspect(path):
    # Only finding types/paths may be printed, never a matched credential.
    tail = b''
    stream = gzip.open if path.suffix == '.gz' else open
    with stream(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            content = tail + chunk
            lower = content.lower()
            for kind, pattern in PATTERNS.items():
                if kind == 'local_identifier' and not any(p in lower for p in (b'/users/', b'/var/folders/', b'@med.')):
                    continue
                if kind == 'signed_access_url' and not any(p in lower for p in (b'x-amz-', b'x-goog-', b'access_token')):
                    continue
                if kind == 'key_literal' and not any(p in content for p in (b'sk-', b'ghp_', b'gho_', b'ghu_', b'ghs_', b'ghr_', b'github_pat_')):
                    continue
                if re.search(pattern, content):
                    raise ValueError(f'Public copy blocked: {kind} in {path.relative_to(ROOT)}')
            tail = content[-1024:]


def included(path, base):
    return (path.is_file() and not path.is_symlink()
            and not any(part.startswith('.') or part == '__pycache__' for part in path.relative_to(base).parts)
            and path.suffix.lower() not in {'.env', '.pyc', '.sqlite3', '.sqlite', '.db', '.pem', '.key', '.log'})


def availability(summary_path):
    """Only aggregate counts may leave the private retrieval workspace."""
    summary = json.loads(summary_path.read_text())
    keys = ('total', 'english_pmids', 'languages_skipped', 'conference_only',
            'articles', 'unobtained_english', 'supplement_files', 'with_supplements',
            'both', 'supplement_only')
    counts = {k: summary[k] for k in keys}
    if any(type(v) is not int or v < 0 for v in counts.values()):
        raise ValueError('Invalid retrieval counts')
    if (counts['total'] != counts['english_pmids'] + counts['languages_skipped'] + counts['conference_only']
            or counts['english_pmids'] != counts['articles'] + counts['unobtained_english']
            or counts['with_supplements'] != counts['both'] + counts['supplement_only']):
        raise ValueError('Inconsistent retrieval counts')
    return {'as_of': datetime.fromisoformat(summary['as_of']).isoformat(),
            'scope': 'Separate full-text retrieval queue. Acquisition does not establish R3 completion.',
            **counts}


def saved_evidence(summary):
    progress = json.loads((ROOT / 'website/dist/data/article_review_progress.json').read_text())
    lines = [f"Screening decisions as of {progress['as_of'][:10]} are counted by report.",
             'A completed screen can still have an unclear decision. Reports from the',
             'same trial can appear separately. These counts measure screening progress',
             'and do not imply paired quantitative extraction for every report.', '',
             '| Stage | Finished | Retained | Unclear | Excluded |',
             '| --- | ---: | ---: | ---: | ---: |']
    for key, label in [('R2', 'R2 abstract'), ('R3', 'R3 full text')]:
        stage = progress['stages'][key]
        counts = [stage[k] for k in ('screening_finished', 'retained', 'unclear', 'excluded')]
        if counts[0] != sum(counts[1:]):
            raise ValueError('Inconsistent screening counts')
        lines.append('| ' + label + ' | ' + ' | '.join(f'{n:,}' for n in counts) + ' |')
    lines.extend(['', 'The saved data incorporate Astra adjudication. Cases awaiting human review',
                  'use the provisional ChatGPT result. See **About** for review details.'])
    if summary:
        lines.extend(['', '## Full-text availability', '',
                      f"The [retrieval summary](release/retrieval_status.json) covers a separate queue of {summary['total']:,} records.",
                      f"As of {summary['as_of'][:10]}, {summary['articles']:,} full texts and {summary['supplement_files']:,} supplement files were obtained.",
                      f"Of {summary['english_pmids']:,} English-language records with a PMID, {summary['unobtained_english']:,} still lacked a full text.",
                      'Retrieval alone does not add R3 decisions or change the estimates.',
                      'Only aggregate counts from this retrieval queue are published.'])
    return '\n'.join(lines)


def build(destination, previous=None, retrieval_summary=None):
    destination = destination.resolve()
    destination.relative_to(ROOT / '_publication')
    if destination.exists():
        raise ValueError('Use a new public checkout destination; never overwrite an existing Git history')
    files = [ROOT / name for name in ('app.py', 'pipeline.py', 'pyproject.toml')]
    files += [ROOT / 'docs' / name for name in DOCS]
    files += [ROOT / 'website' / 'DATA_CONTRACT.md', Path(__file__).resolve()]
    for folder in TREES:
        base = ROOT / folder
        files.extend(path for path in base.rglob('*') if included(path, base))
    base = ROOT / 'website/dist'
    files.extend(path for path in base.rglob('*') if included(path, base))
    # This retired configuration references a removed screening-only prompt.
    files = sorted(set(files) - {ROOT / 'config/r2_retained_2026-10-29.json',
                                 ROOT / 'config/prompts/r2_retained_v1.txt',
                                 ROOT / 'config/prompts/r2_output_schema_v1.json'})
    summary = availability(retrieval_summary) if retrieval_summary else None
    evidence = saved_evidence(summary)
    destination.mkdir(parents=True)
    manifest = {'schema_version': 1, 'repository': 'https://github.com/YushuShi/metaMelanomaTrials',
                'visibility': 'public', 'built_at': datetime.now(timezone.utc).isoformat(),
                'scientific_snapshot_changed': None, 'files': []}
    for source in files:
        relative = source.relative_to(ROOT)
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        original_sha = sha(source)
        compressed = relative.parts[:3] == ('website', 'dist', 'data') and source.suffix == '.json'
        if compressed:
            target = target.with_name(target.name + '.gz')
            with source.open('rb') as original, target.open('wb') as raw:
                with gzip.GzipFile(filename='', mode='wb', fileobj=raw, mtime=0, compresslevel=6) as output:
                    shutil.copyfileobj(original, output)
            verified = hashlib.sha256()
            with gzip.open(target, 'rb') as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                    verified.update(chunk)
            if verified.hexdigest() != original_sha:
                raise ValueError('Lossless snapshot verification failed: ' + str(relative))
        elif str(relative) == 'config/cancer_catalog.json':
            # Keep source names and digests without exposing private machine paths.
            paths = re.sub(r'"/(?:private/)?var/folders/[^"]+?/sources/', '"', source.read_text())
            paths = re.sub(r'"/Users/[^"]+?/CloudStorage/[^/]+/', '"', paths)
            target.write_text(paths)
        elif str(relative) == 'src/metamelanoma/complementary_watch.py':
            target.write_text(re.sub(r"^DEFAULT_NODE = '/Users/[^']+'$", "DEFAULT_NODE = 'node'",
                                     source.read_text(), flags=re.MULTILINE))
        else:
            shutil.copyfile(source, target)
        inspect(target)
        if sha(source) != original_sha:
            raise ValueError('Source changed during release preparation: ' + str(relative))
        if target.stat().st_size >= 100 * 1024 * 1024:
            raise ValueError('GitHub file limit exceeded: ' + str(relative))
        manifest['files'].append({'path': str(target.relative_to(destination)),
                                  'sha256': sha(target), 'bytes': target.stat().st_size,
                                  'original_path': str(relative), 'original_sha256': original_sha,
                                  'original_bytes': source.stat().st_size, 'gzip': compressed})
        if not compressed and manifest['files'][-1]['sha256'] != original_sha:
            if str(relative) not in ('src/metamelanoma/complementary_watch.py', 'config/cancer_catalog.json'):
                raise ValueError(f'Unexpected change to {relative}')
            manifest['files'][-1]['local_paths_removed'] = True
    (destination / '.gitignore').write_text('''__pycache__/
*.py[cod]
.venv/
*.egg-info/
.pytest_cache/
.DS_Store
*.env
*.env.*
*.key
*.pem
/data/
/runs/
/logs/
/artifacts/
/outputs/
/temp/
/archive/
/_publication/
/website/ui_review/
/website/release_history/
/website/dist/data/**/*.json
''')
    (destination / 'README.md').write_text('''# metaMelanomaTrials

Melanoma treatment evidence, an interactive treatment map, study tables,
meta-analysis and sample-size planning.

## Run locally

```sh
git clone https://github.com/YushuShi/metaMelanomaTrials.git
cd metaMelanomaTrials
python app.py
```

Open http://127.0.0.1:5021/. Python 3.11+ is required. Reviewing the saved
website needs no API key, sign-in, Node installation or paid model requests.
Use `python app.py --port 5022` if port 5021 is occupied.

The application opens on **Treatment map**. Related treatments appear together
on radial branches. **Studies** uses a precomputed index for filtering and sorting,
and provides searchable
comparators/interventions, endpoints, advanced filters and CSV downloads.
Comparison views support forest plots, funnel plots, sensitivity analysis and
trial planning when eligible evidence is available. Independent cohorts determine
the model: one individual estimate, two fixed-effect, three or more REML
random-effects. Related publications are consolidated before pooling.

## Saved evidence

''' + evidence + '''

## Saved files

Large result JSON files are stored as deterministic `.json.gz` files. The Python
server transparently serves their original URLs with gzip encoding. Decompressed
bytes match the original scientific files. `release/public_snapshot.json` records
both compressed and original checksums. Do not edit compressed artifacts by hand.

The research pipeline is in `src/metamelanoma`, with schemas, prompts, scientific
configuration, source normalization and tests included. The public snapshot supports
local evidence review. Restarting screening requires the owner's separate original
source corpus, accounting databases, approved plans and private credentials.
`python app.py` never starts those jobs. Do not use `--refresh` without the private
research workspace.

Raw article downloads, complete request/response histories, accounting databases,
credentials and local evidence backups are not distributed. Source identifiers,
citations and selected evidence passages remain in the saved website results.
Third-party articles and excerpts retain their original publishers' rights.

## Development

```sh
python -m pip install -e .
python scripts/unpack_public_snapshot.py
PYTHONPATH=src python -m unittest discover -s tests/current
node --test website/tests/*.cjs
```

Some integration/audit tests require the private original-source workspace and
are therefore unavailable from a public clone. Offline unit checks use fixtures.
See `docs/TREATMENT_MAP.md`, `docs/TREATMENT_NORMALIZATION.md` and
`website/DATA_CONTRACT.md` for the analysis and display contracts.
''')
    (destination / 'AGENTS.md').write_text('''# metaMelanomaTrials public repository

Run the saved website with `python app.py`. Preserve numerical results, cohort
identity, treatment direction and provenance. Saved JSON gzip files are release
artifacts. Include changed artifacts and their producing code together.

Never commit credentials, private request/response archives, downloaded articles,
accounting databases or local backups. The public application reviews a saved
snapshot. Cloning it does not authorize paid model requests or new screening.
Use the December V3 core in `metamelanoma.r2_v3` for R2 eligibility and quantitative
extraction. Preserve reported drug names, counts, outcome estimates, units,
comparisons and source passages. Track screening and extraction separately.
Do not rescreen excluded articles when filling extraction gaps.

The canonical pipeline is `src/metamelanoma`. Historical versions stay in the
owner's local archive. Keep tests focused on changed behavior.
''')
    release = destination / 'release'
    release.mkdir()
    if retrieval_summary:
        report = release / 'retrieval_status.json'
        report.write_text(json.dumps(summary, indent=2) + '\n')
        manifest['retrieval_status'] = {'path': str(report.relative_to(destination)), 'sha256': sha(report)}
    if previous:
        def results(snapshot):
            return {item['original_path']: item['original_sha256'] for item in snapshot['files']
                    if item['original_path'].startswith('website/dist/data/')}
        prior = json.loads(previous.read_text())
        manifest['previous_manifest_sha256'] = sha(previous)
        manifest['scientific_snapshot_changed'] = results(prior) != results(manifest)
    (release / 'public_snapshot.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'destination': str(destination), 'files': len(files),
                      'compressed_payloads': sum(row['gzip'] for row in manifest['files']),
                      'total_bytes': sum(row['bytes'] for row in manifest['files']),
                      'scientific_snapshot_changed': manifest['scientific_snapshot_changed']}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--previous', type=Path, help='Previous release/public_snapshot.json')
    parser.add_argument('--retrieval-summary', type=Path, help='Local retrieval summary for aggregate counts')
    args = parser.parse_args()
    build(args.destination, args.previous, args.retrieval_summary)
