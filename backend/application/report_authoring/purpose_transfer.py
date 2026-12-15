"""Portable Purpose wording. Project facts, source paths and library state stay local."""
from hashlib import sha256
import json
import re

from .wording import purpose_body_title, purpose_template_key, validate_template


PACKAGE = dict(format='connlab.purpose-templates', version=1, chapter=1)
MAX_BYTES = 16 * 1024 * 1024
MAX_ROWS = 10000
_LIMIT = 'Choose a Purpose library up to 16 MiB and 10,000 templates.'
_INVALID = 'Choose a valid ConnLab Purpose JSON file created with Export all.'


def export_package(templates):
    return dict(PACKAGE, templates=[dict(scenario=t['scenario'], text=t['text']) for t in templates])


def encode_package(package):
    content = json.dumps(package, ensure_ascii=False, indent=2).encode('utf-8')
    if len(content) > MAX_BYTES or len(package['templates']) > MAX_ROWS:
        raise ValueError(_LIMIT)
    return content


def read_package(content):
    if len(content) > MAX_BYTES:
        raise ValueError(_LIMIT)
    try:
        data = json.loads(content.decode('utf-8-sig'))
    except (ValueError, RecursionError) as exc:
        raise ValueError(_INVALID) from exc
    if (not isinstance(data, dict) or set(data) != PACKAGE.keys() | {'templates'}
            or any(type(data[k]) is not type(v) or data[k] != v for k, v in PACKAGE.items())
            or not isinstance(data['templates'], list)):
        raise ValueError(_INVALID)
    if len(data['templates']) > MAX_ROWS:
        raise ValueError(_LIMIT)
    return data['templates']


def _problem(row):
    if (not isinstance(row, dict) or set(row) != {'text', 'scenario'}
            or not isinstance(row['scenario'], str) or not isinstance(row['text'], str)):
        return 'Expected wording and a scenario.'
    text = row['text']
    if len(text) > 20000 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', text):
        return 'Use up to 20,000 characters supported by Word.'
    return ' '.join(validate_template(1, text, row['scenario']))


def plan_import(rows, entries):
    # Include archived and pending wording in the index without activating either.
    known = {(t['scenario'], purpose_template_key(t['text'])) for t in entries}
    used = {t['name'].casefold(): t['text'].casefold() for t in entries if t['status'] == 'available'}
    additions, errors = [], []
    skipped = 0
    for index, row in enumerate(rows, 1):
        problem = _problem(row)
        if problem:
            errors.append(f'Row {index} · {problem}')
            continue
        scenario, text = row['scenario'], row['text'].strip()
        key = scenario, purpose_template_key(text)
        if key in known:
            skipped += 1
            continue
        known.add(key)
        title = purpose_body_title(text, scenario, used)
        used[title.casefold()] = text.casefold()
        additions.append(dict(chapter=1, scenario=scenario, text=text, name=title))
    result = dict(new_templates=additions, skipped=skipped, errors=errors)
    # Recompute on the write snapshot so a changed file or library cannot add unreviewed rows.
    result['token'] = sha256(json.dumps(result, ensure_ascii=False).encode('utf-8')).hexdigest()
    return result
