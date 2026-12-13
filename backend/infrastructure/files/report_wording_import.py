"""Resumable report import. A scan never promotes historic text into an active template."""
from hashlib import sha256
import json
from pathlib import PurePosixPath
import re

from backend.application.report_authoring.wording import preview_template
from backend.infrastructure.office.report_authoring.wording_history import read_history, PROJECT
from .report_wording import _key


PARSER = 1
EXCLUDED = re.compile(r'(?:application[ _-]*form|appendi[xc]|test[ _-]*records?|matrix|申请表|测试记录|附录)', re.I)


def report_name(location):
    if (not location or len(location) > 2048 or any(c in location for c in '\\:\0') or
            any(part in ('', '.', '..') for part in location.split('/'))):
        raise ValueError('Choose a file or folder with a relative file name.')
    name = PurePosixPath(location).name
    if (not name.casefold().endswith('.docx') or len(name) > 255 or name.startswith('~')
            or EXCLUDED.search(name)):
        return ''
    return name


def _identify(payload, name):
    warnings = []
    project = PROJECT.search(name)
    rev = re.search(r'(?<![A-Z0-9])Rev(?:ision)?[._\s-]*([A-Z0-9]{1,3})(?![A-Z0-9])', name, re.I)
    project_id = project[0].upper() if project else ''
    revision = rev[1].upper() if rev else ''
    if not project_id or not payload['project'] or project_id != payload['project']:
        warnings.append('Check the report number against the Word header.')
    if not payload['edition'] or not re.search('report', name, re.I):
        warnings.append('Confirm that this file is a test report.')
    if not revision or (payload['revision'] and revision != payload['revision']):
        warnings.append('Check the report revision.')
    customer = bool(re.search(r'\d{3}[AB]?-?CR(?![a-z])|customer', name, re.I))
    if payload['edition'] and customer != (payload['edition'] == 'Customer'):
        warnings.append('Check internal or customer edition.')
    label = ' · '.join([payload['project'] or project_id or name, payload['edition'] or 'Unknown edition',
                        'Rev ' + (payload['revision'] or revision or '?')])
    return label, warnings


def _classify(chapter):
    original = chapter['original']
    proposal = preview_template(chapter['chapter'], original, 'auto', {}, []) if original else {}
    chapter['text'] = proposal.get('text', '')
    chapter['name'] = proposal.get('name', '')
    chapter['scenario'] = proposal.get('scenario', 'custom')
    chapter['warnings'].extend(proposal.get('warnings', []))
    if chapter['scenario'] == 'custom':
        chapter['warnings'].append('Select the use conditions and remove any project facts.')
    if re.search('customer specific testing', original, re.I):
        chapter['warnings'].append('Verify the specification or customer requirement.')
    if re.search(r'[,;]\s*\.$', original):
        chapter['warnings'].append('Check the ending punctuation.')


def _result(row, location, decisions):
    payload = json.loads(row['payload'])
    if payload.get('skipped'):
        return dict(location=location, skipped=True)
    name = report_name(location)
    label, warnings = _identify(payload, name)
    for item in payload['chapters']:
        item['warnings'].extend(warnings)
        item['reviewed'] = item['chapter'] in decisions
        models = re.findall(r'\b([a-z]{2,})[ -]?(\d{3,})\b', item['original'], re.I)
        if any(re.search(r'\b' + code + r'[ -]?\d{3,}\b', name, re.I)
               and not re.search(r'\b' + code + r'[ -]?' + number + r'\b', name, re.I)
               for code, number in models):
            item['warnings'].append('Product name conflicts with the file name.')
    return dict(digest=row['digest'], location=location, label=label, chapters=payload['chapters'])


class WordingImport:
    def __init__(self, library):
        self.library = library

    def lookup(self, digest, location):
        if not report_name(location):
            return dict(location=location, skipped=True)
        with self.library.transaction(write=True) as db:
            row = db.execute('SELECT * FROM wording_scan WHERE digest=? AND parser=?', (digest, PARSER)).fetchone()
            if not row:
                return None
            if location != row['location']:
                db.execute('UPDATE wording_scan SET location=? WHERE digest=?', (location, digest))
            decisions = {r[0] for r in db.execute('SELECT chapter FROM wording_decision WHERE digest=?', (digest,))}
            return dict(_result(row, location, decisions), reused=True)

    def inspect(self, location, content):
        if not content or len(content) > 50 * 1024 * 1024:
            raise ValueError('Choose a non-empty Word file up to 50 MB.')
        digest = sha256(content).hexdigest()
        cached = self.lookup(digest, location)
        if cached:
            return cached
        payload = read_history(content)
        if not payload:
            payload = dict(skipped=True)
        for chapter in payload.get('chapters', []):
            _classify(chapter)
        serialized = json.dumps(payload, ensure_ascii=False)
        with self.library.transaction(write=True) as db:
            db.execute('INSERT OR REPLACE INTO wording_scan VALUES (?,?,?,?)',
                       (digest, PARSER, location, serialized))
        return dict(_result(dict(digest=digest, payload=serialized), location, set()), reused=False)

    def review(self, chapter, digests, pattern):
        """Only identical, unflagged proposals may be reviewed together."""
        with self.library.transaction(write=True) as db:
            sources = []
            for digest in dict.fromkeys(digests):
                row = db.execute('SELECT * FROM wording_scan WHERE digest=? AND parser=?', (digest, PARSER)).fetchone()
                if not row or db.execute('SELECT 1 FROM wording_decision WHERE digest=? AND chapter=?',
                                         (digest, chapter)).fetchone():
                    raise ValueError('The source changed or was reviewed. Scan it again.')
                report = _result(row, row['location'], set())
                if report.get('skipped'):
                    raise ValueError('This file has no reusable chapter.')
                proposed = next(c for c in report['chapters'] if c['chapter'] == chapter)
                if pattern and proposed['warnings'] and proposed['original'].strip() == pattern['text'].strip():
                    raise ValueError('Remove project-specific information and set variables before keeping this source.')
                if len(digests) > 1 and (not pattern or proposed['warnings'] or _key(pattern) != _key(proposed)
                                         or pattern['scenario'] != proposed['scenario']):
                    raise ValueError('Check conflicting or edited candidates individually.')
                sources.append((digest, report['label']))
            saved = self.library._save(db, dict(pattern, chapter=chapter), sources=sources, candidate=True) if pattern else None
            db.executemany('INSERT INTO wording_decision VALUES (?,?,?)',
                           ((digest, chapter, saved['id'] if saved else '') for digest, _ in sources))
            return saved
