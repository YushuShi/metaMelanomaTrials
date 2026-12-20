"""Read old one-file snapshots and hash-verified December quantitative releases."""
from __future__ import annotations

import gzip
import hashlib
import json
import re
from pathlib import Path

from .io import atomic_bytes, canonical, digest

PART = re.compile(r"quantitative_part_\d{4}_[a-f0-9]{16}\.json")


def _read(path):
    return path.read_bytes() if path.exists() else gzip.decompress(path.with_suffix('.json.gz').read_bytes())


def load_snapshot(path, *, manifest_bytes=None):
    path = Path(path)
    snapshot = json.loads(manifest_bytes if manifest_bytes is not None else _read(path))
    if 'quantitative_parts' not in snapshot:
        return snapshot
    if not snapshot['quantitative_parts'] or 'articles' in snapshot:
        raise ValueError('Malformed quantitative manifest')
    snapshot['articles'] = []
    clinical = snapshot['clinical_evidence']
    clinical.update(articles=[], evidence_registry={})
    seen = set()
    for item in snapshot['quantitative_parts']:
        name = item['file']
        if not PART.fullmatch(name) or name in seen:
            raise ValueError('Invalid quantitative part reference')
        seen.add(name)
        data = _read(path.with_name(name))
        if digest(data) != item['sha256']:
            raise ValueError('Mismatched quantitative part: ' + name)
        part = json.loads(data)
        snapshot['articles'].extend(part['articles'])
        clinical['articles'].extend(part['clinical'])
        if not clinical['evidence_registry'].keys().isdisjoint(part['evidence']):
            raise ValueError('Duplicate source evidence')
        clinical['evidence_registry'].update(part['evidence'])
    return snapshot


def save_snapshot(path, payload, *, part_bytes=16_000_000):
    """Shard by section and hash the exact canonical clinical document in one pass."""
    parts = []
    clinical = payload['clinical_evidence']
    sha = hashlib.sha256()
    for key, items in [('articles', payload['articles']), ('clinical', clinical['articles']),
                       ('evidence', clinical['evidence_registry'])]:
        evidence = key == 'evidence'
        if key == 'clinical':
            sha.update(b'{"articles":[')
        elif evidence:
            sha.update(b'],"evidence_registry":{')
        head, tail = {
            'articles': (b'{"articles":[', b'],"clinical":[],"evidence":{}}'),
            'clinical': (b'{"articles":[],"clinical":[', b'],"evidence":{}}'),
            'evidence': (b'{"articles":[],"clinical":[],"evidence":{', b'}}'),
        }[key]
        def flush(buffer):
            data = head + buffer + tail
            checksum = digest(data)
            name = f'quantitative_part_{len(parts):04d}_{checksum[:16]}.json'
            target = path.with_name(name)
            if not target.exists() or digest(target.read_bytes()) != checksum:
                atomic_bytes(target, data)
            parts.append({'file': name, 'sha256': checksum, 'bytes': len(data)})

        buffer = bytearray()
        for index, item in enumerate(sorted(items) if evidence else items):
            row = canonical(item) + b':' + canonical(items[item]) if evidence else canonical(item)
            if key != 'articles':
                if index:
                    sha.update(b',')
                sha.update(row)
            if buffer and len(buffer) + len(row) > part_bytes:
                flush(buffer)
                buffer.clear()
            if buffer:
                buffer.append(44)
            buffer.extend(row)
        if buffer:
            flush(buffer)

    sha.update(b'}}')
    clinical['content_sha256'] = sha.hexdigest()
    payload['quantitative_parts'] = parts
    manifest = {k:v for k,v in payload.items() if k not in ('articles', 'clinical_evidence')}
    manifest['clinical_evidence'] = {k:v for k,v in clinical.items() if k not in ('articles', 'evidence_registry')}
    data = canonical(manifest)
    atomic_bytes(path, data)
    return data
