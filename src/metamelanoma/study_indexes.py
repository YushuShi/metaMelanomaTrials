"""Build and verify the local interactive Studies release from saved evidence."""
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from .io import atomic_bytes, canonical

BUILDERS = ('study_filter_index', 'study_treatment_views', 'study_facets',
            'advanced_fast', 'node_study_previews')
ASSETS = {
    'study_filter_index': 'study_filters/index.json.gz',
    'node_study_previews': 'node_study_previews/index.json',
    **{name: name+'.json' for name in ('advanced_fast', 'advanced_bindings',
        'study_publications', 'study_trial_selectors', 'study_facets', 'study_treatments')},
}
CLIENTS = ('study_filter_worker', 'study_cells', 'study_selector', 'study_report',
           'treatment_picker', 'treatment_node_studies', 'advanced_fast')


def _read(directory, name):
    raw = (directory / name).read_bytes()
    return gzip.decompress(raw) if name.endswith('.gz') else raw


def _digest(data):
    return sha256(data).hexdigest()


def verified_files(directory, version):
    """Walk signed indices only. Ignore stale shards from earlier publications."""
    if 'study_filter_index_sha256' not in version:
        return []
    files = []

    def check(name, digest):
        data = _read(directory, name)
        if _digest(data) != digest:
            raise ValueError('Interactive table checksum mismatch for '+name)
        files.append(name)
        return data

    tables = {}
    for key, name in ASSETS.items():
        item = tables[key] = json.loads(check(name, version[key+'_sha256']))
        for tag, field in (('source', 'source_file_sha256'), ('graph', 'graph_content_sha256')):
            if item.get(tag, item.get(field)) != version[field]:
                raise ValueError('Inconsistent release for '+name)
    index = tables['study_filter_index']
    for i, digest in enumerate(index['parts']):
        check(f'study_filters/part_{i}.json.gz', digest)
    for endpoint, row in index['endpoints'].items():
        if not re.fullmatch('[a-zA-Z0-9_]+', endpoint):
            raise ValueError('Invalid endpoint')
        check('study_filters/endpoint_'+endpoint+'.json.gz', row['hash'])
    for key in ('study_facets', 'study_treatments'):
        for row in tables[key]['views'].values():
            if not re.fullmatch(r'(?:clinical|treatment)_\d+', row['file']):
                raise ValueError('Invalid study view')
            check('study_filters/'+row['file']+'.json.gz', row['sha256'])
    for row in tables['node_study_previews']['nodes'].values():
        if not re.fullmatch(r'node_\d+\.json', row['file']):
            raise ValueError('Invalid node view')
        check('node_study_previews/'+row['file'], row['sha256'])
    return files


def bind(root, receipts):
    """Switch the version manifest only after every component verifies."""
    directory = root/'website/dist/data'
    path = directory/'treatment_map_version.json'
    version = json.loads(path.read_bytes())
    producers = version['producer_sha256']
    scripts = ['website/scripts/'+name+'.cjs' for name in BUILDERS]
    clients = ['website/dist/'+name+'.js' for name in CLIENTS]
    for receipt in receipts:
        version.update(receipt['hashes'])
        scripts.extend(receipt['producers'])
    for name in sorted(set(scripts+clients+['src/metamelanoma/study_indexes.py'])):
        digest = _digest((root/name).read_bytes())
        if name in producers and producers[name] != digest:
            raise ValueError('Changed producer during Studies build: '+name)
        producers[name] = digest
    if not all(version.get(key+'_sha256') for key in ASSETS):
        raise ValueError('Incomplete interactive release')
    verified_files(directory, version)
    atomic_bytes(path, canonical(version))


def build(root):
    root = Path(root).resolve()
    receipts = []
    for name in BUILDERS:
        print('Preparing local Studies files with '+name, flush=True)
        args = ['node', str(root/'website/scripts'/(name+'.cjs')), str(root)]
        if name == 'study_treatment_views':
            args.append(receipts[0]['hashes']['study_filter_index_sha256'])
        output = subprocess.check_output(args, cwd=root)
        receipts.append(json.loads(output))
    bind(root, receipts)
