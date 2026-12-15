"""Chapter-specific wording packages. Facts, source paths and library state stay local."""
from hashlib import sha256
import json
import re

from . import conclusion_templates as conclusions
from .wording import purpose_body_title, purpose_template_key, validate_template


PACKAGES = {
    1: dict(format='connlab.purpose-templates', version=1, chapter=1),
    2: dict(format='connlab.conclusion-templates', version=1, chapter=2),
}
MAX_BYTES = 16 * 1024 * 1024
MAX_ROWS = 10000
_LIMIT = 'Choose a template library up to 16 MiB and 10,000 templates.'


def export_package(templates, chapter=1):
    rows = [dict(scenario=item['scenario'], text=conclusions.editable(item)['text'])
            for item in templates if item['chapter'] == chapter]
    return dict(PACKAGES[chapter], templates=rows)


def encode_package(package):
    content = json.dumps(package, ensure_ascii=False, indent=2).encode('utf-8')
    if len(content) > MAX_BYTES or len(package['templates']) > MAX_ROWS:
        raise ValueError(_LIMIT)
    return content


def read_package(content, chapter=1):
    if len(content) > MAX_BYTES:
        raise ValueError(_LIMIT)
    header = PACKAGES[chapter]
    name = 'Purpose' if chapter == 1 else 'Conclusions'
    invalid = f'Choose a valid ConnLab {name} JSON file created with Export all.'
    try:
        data = json.loads(content.decode('utf-8-sig'))
    except (ValueError, RecursionError) as exc:
        raise ValueError(invalid) from exc
    if (not isinstance(data, dict) or set(data) != header.keys() | {'templates'}
            or any(type(data[k]) is not type(v) or data[k] != v for k, v in header.items())
            or not isinstance(data['templates'], list)):
        raise ValueError(invalid)
    if len(data['templates']) > MAX_ROWS:
        raise ValueError(_LIMIT)
    return data['templates']


def _problem(row, chapter):
    if (not isinstance(row, dict) or set(row) != {'text', 'scenario'}
            or not isinstance(row['scenario'], str) or not isinstance(row['text'], str)):
        return 'Expected wording and a scenario.'
    text = row['text']
    if len(text) > 20000 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]', text):
        return 'Use up to 20,000 characters supported by Word.'
    problems = validate_template(chapter, text, row['scenario'])
    if chapter == 2 and not problems:
        visible = conclusions.visible_text(text, row['scenario'])
        if visible != text:
            problems = validate_template(chapter, visible, row['scenario'])
    return ' '.join(problems)


def plan_import(rows, entries, chapter=1):
    # Include archived and pending wording in the index without activating either.
    entries = [conclusions.editable(item) for item in entries]
    known = {(t['scenario'], purpose_template_key(t['text'])) for t in entries}
    used = {t['name'].casefold(): t['text'].casefold() for t in entries if t['status'] == 'available'}
    additions, errors = [], []
    skipped = 0
    for index, row in enumerate(rows, 1):
        problem = _problem(row, chapter)
        if problem:
            errors.append(f'Row {index} · {problem}')
            continue
        scenario, text = row['scenario'], row['text'].strip()
        if chapter == 2:
            text = conclusions.visible_text(text, scenario)
        key = scenario, purpose_template_key(text)
        if key in known:
            skipped += 1
            continue
        known.add(key)
        title = (purpose_body_title if chapter == 1 else conclusions.title)(text, scenario, used)
        used[title.casefold()] = text.casefold()
        additions.append(dict(chapter=chapter, scenario=scenario, text=text, name=title))
    result = dict(new_templates=additions, skipped=skipped, errors=errors)
    # Recompute on the write snapshot so a changed file or library cannot add unreviewed rows.
    result['token'] = sha256(json.dumps(result, ensure_ascii=False).encode('utf-8')).hexdigest()
    return result
