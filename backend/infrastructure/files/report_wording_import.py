"""Resumable report import. A scan never promotes historic text into an active template."""
from hashlib import sha256
import json
import logging
from pathlib import PurePosixPath
import re

from backend.application.report_authoring.wording import preview_template
from backend.infrastructure.office.report_authoring.wording_history import read_history, PROJECT
from backend.application.report_authoring.purpose_history import historical_purpose, NON_REPORT
from .report_wording import _key


logger = logging.getLogger(__name__)
PARSER = 1
REVISION = re.compile(r'(?<![A-Z0-9])Rev(?:ision)?[._\s-]*([A-Z0-9]{1,3})(?![A-Z0-9])', re.I)


def report_name(location):
    if (not location or len(location) > 2048 or any(c in location for c in '\\:\0') or
            any(part in ('', '.', '..') for part in location.split('/'))):
        raise ValueError('Choose a file or folder with a relative file name.')
    name = PurePosixPath(location).name
    if (not name.casefold().endswith('.docx') or len(name) > 255 or name.startswith('~')
            or NON_REPORT.search(name)):
        return ''
    return name


def _identify(payload, name):
    warnings = []
    project = PROJECT.search(name)
    rev = REVISION.search(name)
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
    proposal = preview_template(chapter['chapter'], original, 'auto', {}, [], historical=True) if original else {}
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


def _purpose_view(payload, location, digest):
    name = report_name(location)
    if not name or not payload or payload.get('skipped'):
        return None
    purpose = next((item for item in payload['chapters'] if item['chapter'] == 1), None)
    if not purpose or not purpose['original'].strip():
        return None
    _, issues = _identify(payload, name)
    proposal = historical_purpose(purpose['original'])
    proposal['warnings'].extend(issues)
    proposal['warnings'].extend(note for note in purpose.get('warnings', [])
                                if note.startswith(('Protected content', 'Check the source report headings')))
    project = PROJECT.search(name)
    revision = REVISION.search(name)
    return dict(id='history:' + digest[:40], location=location, original=purpose['original'],
                project=payload['project'] or (project[0].upper() if project else ''),
                edition=payload['edition'],
                revision=payload['revision'] or (revision[1].upper() if revision else ''), **proposal)


def inspect_purpose(location, content):
    """Temporary lookup and indexed previews never retain the supplied file or promote wording."""
    if not report_name(location) or not 0 < len(content) <= 50 * 1024 * 1024:
        raise ValueError('Choose a Word test report (.docx) up to 50 MB.')
    try:
        payload = read_history(content)
    except Exception as exc:
        # DOCX packages are supplied by the operator, and each package reader
        # has a different exception family for unreadable or protected parts.
        logger.info('Cannot inspect Purpose in %r', location, exc_info=True)
        raise ValueError('Cannot read this Word report. Check the selected file.') from exc
    view = _purpose_view(payload, location, sha256(content).hexdigest())
    if not view:
        raise ValueError('Choose a test report with a readable Purpose chapter.')
    return view


def _legacy_purpose(row):
    if row.get('rows') or row.get('series') or not row.get('text', '').strip():
        return None
    source = row.get('source_name') or row.get('name') or 'Earlier wording'
    number, revision = PROJECT.search(source), REVISION.search(source)
    return dict(id='history:' + sha256(row['id'].encode()).hexdigest()[:40],
                project=number[0].upper() if number else '', edition='',
                revision=revision[1].upper() if revision else '', location=source,
                title=row.get('name', ''), original=row['text'], **historical_purpose(row['text']))


class WordingImport:
    def __init__(self, library):
        self.library = library

    def purposes(self):
        """Read previously selected sources, including scans still awaiting template review."""
        if not self.library.path.is_file():
            return []
        items = []
        with self.library.transaction() as db:
            scans = db.execute('SELECT * FROM wording_scan WHERE parser=? ORDER BY rowid DESC', (PARSER,))
            for row in scans:
                try:
                    item = _purpose_view(json.loads(row['payload']), row['location'], row['digest'])
                    if item:
                        items.append(item)
                except (LookupError, ValueError, TypeError, AttributeError):
                    logger.warning('Skipping an unreadable Purpose source %s', row['digest'], exc_info=True)
            for row in db.execute('SELECT id,payload FROM patterns WHERE chapter=1 ORDER BY rowid DESC'):
                try:
                    item = _legacy_purpose(json.loads(row['payload']))
                    if item:
                        items.append(item)
                except (LookupError, ValueError, TypeError, AttributeError):
                    logger.warning('Skipping unreadable legacy wording %s', row['id'], exc_info=True)
        return items

    def lookup(self, digest, location):
        if not report_name(location):
            return dict(location=location, skipped=True)
        with self.library.transaction(write=True) as db:
            row = db.execute('SELECT * FROM wording_scan WHERE digest=? AND parser=?', (digest, PARSER)).fetchone()
            if not row:
                return None
            if location != row['location']:
                db.execute('UPDATE wording_scan SET location=? WHERE digest=?', (location, digest))
            return self._scan_result(db, row, location, reused=True)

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
            return self._scan_result(db, dict(digest=digest, payload=serialized), location, reused=False)

    def _scan_result(self, db, row, location, *, reused):
        digest = row['digest']
        decisions = {r[0] for r in db.execute('SELECT chapter FROM wording_decision WHERE digest=?', (digest,))}
        report = _result(row, location, decisions)
        purpose = next((chapter for chapter in report.get('chapters', ()) if chapter['chapter'] == 1), None)
        if purpose and not purpose['reviewed'] and not purpose['warnings']:
            match = self._matching_available_purpose(db, purpose)
            if match:
                self.library._associate_sources(db, match, [(digest, report['label'])])
                db.execute('INSERT INTO wording_decision VALUES (?,?,?)', (digest, 1, match['id']))
                purpose['reviewed'] = True
                report['purpose_linked'] = True
        return dict(report, reused=reused)

    def _matching_available_purpose(self, db, purpose):
        scenario, wording = purpose['scenario'], _key(purpose)
        matches = [item for item in self.library._entries(db, 1)
                   if item['status'] == 'available' and not item.get('legacy')
                   and item['scenario'] == scenario and _key(item) == wording]
        return matches[0] if len(matches) == 1 else None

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
