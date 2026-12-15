"""Immutable wording versions in ChapterPatterns, with separate state for each series."""
from collections import defaultdict
from contextlib import closing, contextmanager
import json
import re
import sqlite3
from uuid import uuid4

from backend.application.report_authoring import conclusion_templates as conclusions
from backend.application.report_authoring.purpose_transfer import export_package, plan_import, read_package
from backend.application.report_authoring.wording import (
    project_earlier_purpose_titles, purpose_template_key, purpose_template_name, seed_templates, validate_template,
)
from .report_chapter_patterns import ChapterPatterns


def _key(item):
    # Keep paragraph breaks and soft returns distinct. Only typographic variants collapse.
    return re.sub(r'[ \t]+', ' ', item['text'].strip().replace('’', "'").casefold())


_UNSAFE_NAME = re.compile(r'\b(?:DL|GS)[ -]\d|\d\s*(?:°|m/s)|[\x00-\x1f]', re.I)


def _check(item):
    if not item['name'].strip() or not item['text'].strip():
        raise ValueError('Enter the template name and reusable wording.')
    if _UNSAFE_NAME.search(item['name']):
        raise ValueError('Use a generic name without project numbers or results.')
    if re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', item['text']):
        raise ValueError('Remove characters that Word cannot store.')
    warnings = validate_template(item['chapter'], item['text'], item['scenario'])
    if warnings:
        raise ValueError(' '.join(warnings))


class WordingLibrary(ChapterPatterns):
    def __init__(self, root, project_label=''):
        super().__init__(root)
        self.project_label = project_label

    @contextmanager
    def transaction(self, *, write=False):
        with closing(self._connect()) as db, db:
            db.row_factory = sqlite3.Row
            db.executescript("""
                CREATE TABLE IF NOT EXISTS wording_series(
                    series TEXT PRIMARY KEY, chapter INTEGER, scenario TEXT, status TEXT, preferred INTEGER);
                CREATE TABLE IF NOT EXISTS wording_event(
                    series TEXT, action TEXT, at_time TEXT DEFAULT CURRENT_TIMESTAMP);
                CREATE TABLE IF NOT EXISTS wording_use(
                    series TEXT, project TEXT, report TEXT, version_id TEXT, used_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(series, project, report));
                CREATE TABLE IF NOT EXISTS wording_source(
                    series TEXT, source TEXT, version_id TEXT, label TEXT, PRIMARY KEY(series, source));
                CREATE TABLE IF NOT EXISTS wording_scan(
                    digest TEXT PRIMARY KEY, parser INTEGER, location TEXT, payload TEXT);
                CREATE TABLE IF NOT EXISTS wording_decision(
                    digest TEXT, chapter INTEGER, version_id TEXT, PRIMARY KEY(digest,chapter));
            """)
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield db

    def list(self, chapter):
        with self.transaction() as db:
            return [self._summary(item) for item in self._entries(db, chapter) if item['status'] == 'available']

    def manage(self, chapter):
        with self.transaction() as db:
            return self._entries(db, chapter, details=True)

    @staticmethod
    def _summary(item):
        return {key: value for key, value in item.items() if key not in ('history', 'sources', 'legacy', 'events', 'was_candidate', 'original_status')}

    def _entries(self, db, chapter, *, details=False):
        """Seeds are virtual until a state change. Older collections require review before use."""
        versions = defaultdict(list)
        originals = []
        for seed in seed_templates(chapter):
            versions[seed['id']].append(dict(seed, series=seed['id'], version=1))
        for row in db.execute('SELECT payload FROM patterns WHERE chapter=? ORDER BY rowid', (chapter,)):
            entry = json.loads(row[0])
            if 'series' in entry:
                versions[entry['series']].append(entry)
            elif not entry.get('rows') and details:
                originals.append(entry)

        by_text = defaultdict(list)
        for series, values in versions.items():
            # A shared template has no local provenance. Matching words alone must
            # not absorb an earlier candidate or reassign an existing source.
            if not values[0].get('shared_template'):
                by_text[_key(values[-1])].append(series)
        # Identical evidence tokens can mean all, tested, a specific section, or a single item.
        # Without provenance an older row cannot be assigned to one of those scopes.
        known = {text: ids[0] for text, ids in by_text.items() if len(ids) == 1}
        sources = defaultdict(list)
        for old in originals:
            key = _key(old)
            series = old['id'] if old['id'] in versions else known.setdefault(key, old['id'])
            if not versions[series]:
                versions[series].append(dict(old, series=series, legacy=True, version=1, scenario='custom'))
            if old['id'] == series and versions[series][0]['id'] != series:
                versions[series].insert(0, dict(old, series=series, legacy=True, version=1, scenario='custom'))
            sources[series].append(dict(label=old.get('source_name') or old['name'], source=old.get('source_sha256', '')))
        events = defaultdict(list)
        if details:
            for event in db.execute('SELECT * FROM wording_event ORDER BY rowid DESC'):
                events[event['series']].append(dict(action=event['action'], when=event['at_time']))
            for row in db.execute('SELECT * FROM wording_source LEFT JOIN wording_scan ON digest=source'):
                source = dict(label=row['label'], source=row['source'], version_id=row['version_id'])
                if row['series'] not in versions:
                    continue
                if row['location']:
                    original = next((c for c in json.loads(row['payload'])['chapters']
                                     if c['chapter'] == chapter), None)
                    source.update(location=row['location'], original=original)
                sources[row['series']].append(source)
        labels = defaultdict(list)
        if not details:
            for series, label, location in db.execute("""
                    SELECT series, label, location FROM wording_source
                    LEFT JOIN wording_scan ON digest=source"""):
                labels[series].extend(value for value in (label, location) if value)
        states = {r['series']: r for r in db.execute('SELECT * FROM wording_series WHERE chapter=?', (chapter,))}
        usage = {r[0]: r[1:] for r in db.execute('SELECT series,count(*),max(used_at) FROM wording_use GROUP BY series')}
        pairs = self._pairs(db) if chapter == 2 else {}
        entries = []
        for series, rows in versions.items():
            entry = rows[-1]
            if labels.get(series):
                entry = dict(entry, source_labels=list(dict.fromkeys(labels[series])))
            state = states.get(series)
            uses, last = usage.get(series, (0, ''))
            status = state['status'] if state else ('candidate' if entry.get('legacy') else 'available')
            entries.append(dict(entry, preferred=bool(state and state['preferred']), uses=uses, last_used=last,
                                paired_purposes=pairs.get(series, {}), events=events[series],
                                status='archived' if status == 'archived_candidate' else status,
                                was_candidate=status == 'archived_candidate', sources=sources[series], history=rows[:-1][::-1]))
        if chapter == 1:
            project_earlier_purpose_titles(entries)
        return entries

    @staticmethod
    def _pairs(db):
        # Both chapters must be reviewed. Count each project once per pairing, regardless of edition.
        counts = defaultdict(dict)
        for row in db.execute("""
                SELECT conclusion.series, purpose.scenario, COUNT(DISTINCT json_extract(scan.payload,'$.project'))
                FROM wording_scan scan JOIN wording_source p ON p.source=scan.digest
                JOIN wording_source c ON c.source=scan.digest
                JOIN wording_series purpose ON p.series=purpose.series AND purpose.chapter=1
                JOIN wording_series conclusion ON c.series=conclusion.series AND conclusion.chapter=2
                WHERE purpose.status='available' AND conclusion.status='available'
                    AND json_extract(scan.payload,'$.project')!=''
                GROUP BY conclusion.series,purpose.scenario
        """):
            counts[row[0]][row[1]] = row[2]
        return counts

    @staticmethod
    def _current(entries, identifier):
        for entry in entries:
            if entry['id'] == identifier:
                return entry
        raise ValueError('This template changed. Refresh the library before continuing.')

    @staticmethod
    def _state(db, item):
        if item['preferred']:
            db.execute("""INSERT INTO wording_event(series,action)
                        SELECT series, 'Preference cleared' FROM wording_series
                        WHERE chapter=? AND scenario=? AND preferred=1 AND series!=?""",
                       (item['chapter'], item['scenario'], item['series']))
            db.execute('UPDATE wording_series SET preferred=0 WHERE chapter=? AND scenario=?',
                       (item['chapter'], item['scenario']))
        db.execute('INSERT OR REPLACE INTO wording_series VALUES (?,?,?,?,?)',
                   (item['series'], item['chapter'], item['scenario'],
                    'archived_candidate' if item['status'] == 'archived' and item.get('was_candidate')
                    else item['status'], item['preferred']))

    def change(self, chapter, identifier, action):
        with self.transaction(write=True) as db:
            item = self._current(self._entries(db, chapter, details=True), identifier)
            label = {'prefer':'Set preferred', 'unprefer':'Preference cleared', 'archive':'Archived',
                     'enable':'Made available', 'restore':'Restored', 'undo_archive':'Restored'}.get(action)
            if action == 'archive' and item['status'] != 'archived':
                if item['preferred']:
                    label = 'Archived preferred'
                item.update(status='archived', preferred=False, was_candidate=item['status'] == 'candidate')
            elif action in ('restore', 'undo_archive') and item['status'] == 'archived':
                # Never promote an unreviewed source or replace a newly chosen preference.
                item['status'] = 'candidate' if item['was_candidate'] else 'available'
                if ((chapter == 1 or action == 'undo_archive') and item['status'] == 'available'
                        and item['events'] and item['events'][0]['action'] == 'Archived preferred'):
                    preferred = db.execute(
                        "SELECT 1 FROM wording_series WHERE chapter=? AND scenario=? AND status='available' AND preferred=1",
                        (chapter, item['scenario']),
                    ).fetchone()
                    item['preferred'] = preferred is None
            elif action == 'enable' and item['status'] == 'candidate' and not item.get('legacy'):
                _check(item)
                item.update(status='available')
            elif action in ('prefer', 'unprefer') and item['status'] == 'available':
                item.update(preferred=action == 'prefer')
            else:
                raise ValueError('Review this template before changing its availability.')
            self._state(db, item)
            db.execute('INSERT INTO wording_event(series,action) VALUES (?,?)', (item['series'], label))
            return self._summary(item)

    def save(self, pattern, *, project_id):
        with self.transaction(write=True) as db:
            return self._save(db, pattern, sources=[('project:' + project_id, self.project_label or project_id)])

    def _save(self, db, pattern, *, sources, candidate=False):
        chapter, scenario = pattern['chapter'], pattern['scenario']
        current = pattern.get('version_of')
        entries = self._entries(db, chapter, details=bool(current))
        previous = self._current(entries, current) if current else None
        # A change from 'tested' to 'all' is a different claim. Keep the
        # original series, preferences and counts attached to its scope.
        variant = bool(chapter == 2 and previous and previous['status'] == 'available'
                       and previous['scenario'] != scenario)
        if variant:
            previous = current = None
        # Re-evaluate against the write snapshot. Another save can claim the preview title.
        legacy_name = (previous and previous.get('legacy') and pattern['name'].strip() == previous['name'].strip()
                       and _UNSAFE_NAME.search(pattern['name']))
        automatic = bool(pattern.get('auto_name') or legacy_name)
        if automatic:
            active = [item for item in entries if item['status'] == 'available']
            if chapter == 1:
                name = purpose_template_name(pattern['text'], scenario, active, current)
            else:
                used = {e['name'].casefold(): conclusions.editable(e)['text'].casefold()
                        for e in active if e['id'] != current}
                name = conclusions.title(pattern['text'], scenario, used)
            pattern = dict(pattern, name=name)
        _check(pattern)
        if previous and previous['status'] == 'archived':
            raise ValueError('Restore this template before editing it.')
        if previous and previous.get('legacy') and _key(previous) == _key(pattern) and '{{' not in pattern['text']:
            raise ValueError('Replace earlier project details with variables before enabling this wording.')
        if previous and previous['status'] == 'available' and previous['scenario'] != scenario:
            raise ValueError('Use Save as variant for different conditions. Existing usage belongs to the original scenario.')
        # Check the live library inside the write transaction, even after a clean preview.
        adding = not current and not candidate
        eligible = (e for e in entries if not e.get('legacy') and e['scenario'] == scenario)
        if adding or chapter == 2:
            # Older libraries can contain both archived and active typography variants.
            key = purpose_template_key(conclusions.editable(pattern)['text'])
            matches = (e for e in eligible if purpose_template_key(conclusions.editable(e)['text']) == key)
            duplicate = min(matches, key=lambda e: e['status'] != 'available', default=None)
        else:
            key = _key(pattern)
            duplicate = next((e for e in eligible if _key(e) == key), None)
        if duplicate and previous and duplicate['id'] != current:
            raise ValueError('This wording already exists in another series. Use that template instead.')
        if duplicate and duplicate['status'] == 'archived' and not candidate:
            label = 'Purpose' if chapter == 1 else 'Conclusions'
            place = f'Archived {label} templates under More tools'
            raise ValueError(f'This wording is archived. Restore it in {place}.')
        if duplicate and (not previous or (duplicate['name'], conclusions.editable(duplicate)['text']) == (pattern['name'], pattern['text'])):
            item = duplicate
            if not candidate:
                item['status'] = 'available'
        else:
            item = self._new_version(db, pattern, previous, automatic, candidate)
        if pattern.get('preferred') is not None and not candidate:
            item['preferred'] = pattern['preferred']
            db.execute('INSERT INTO wording_event(series,action) VALUES (?,?)',
                       (item['series'], 'Set preferred' if item['preferred'] else 'Preference cleared'))
        self._state(db, item)
        self._associate_sources(db, item, sources)
        result = self._summary(item)
        if adding and duplicate:
            result['reused'] = True
        if variant:
            result['saved_variant'] = True
        return result

    @staticmethod
    def _new_version(db, pattern, previous, automatic, candidate, *, shared=False):
        chapter, scenario = pattern['chapter'], pattern['scenario']
        item = dict(chapter=chapter, scenario=scenario, name=pattern['name'].strip(),
                    text=pattern['text'].strip(), version=previous['version'] + 1 if previous else 1,
                    original_status='candidate' if candidate else 'available')
        # A superseded wording may later be saved as an independent variant.
        item['id'] = uuid4().hex
        item['series'] = previous['series'] if previous else item['id']
        if shared:
            item['shared_template'] = True
        if automatic:
            item['auto_name'] = True
        if previous and not previous.get('legacy'):
            names = [previous['name'], *previous.get('name_aliases', [])]
            item['name_aliases'] = list(dict.fromkeys(n for n in names if n != item['name']))
        db.execute('INSERT INTO patterns VALUES (?,?,?)', (item['id'], chapter, json.dumps(item, ensure_ascii=False)))
        db.execute('INSERT INTO wording_event(series,action) VALUES (?,?)',
                   (item['series'], 'Saved v' + str(item['version'])))
        carry = previous and previous['scenario'] == scenario and previous['preferred']
        item.update(status=item['original_status'], preferred=bool(carry),
                    uses=previous['uses'] if previous else 0, last_used=previous['last_used'] if previous else '')
        return item

    def export_purpose(self):
        return export_package(self.list(1))

    def import_purpose(self, content, *, token=None):
        return self.import_templates(1, content, token=token)

    def import_templates(self, chapter, content, *, token=None):
        rows = read_package(content, chapter)
        with self.transaction(write=token is not None) as db:
            plan = plan_import(rows, self._entries(db, chapter, details=True), chapter)
            if token is None:
                return plan
            if token != plan['token']:
                raise ValueError('The file or library changed. Select the file again to review the new list.')
            for pattern in plan['new_templates']:
                item = self._new_version(db, pattern, previous=None, automatic=True, candidate=False, shared=True)
                self._state(db, item)
            return dict(imported=len(plan['new_templates']), skipped=plan['skipped'])

    @staticmethod
    def _associate_sources(db, item, sources):
        db.executemany('INSERT OR IGNORE INTO wording_source VALUES (?,?,?,?)',
                       ((item['series'], source_id, item['id'], label) for source_id, label in sources))

    def record_use(self, template_id, project_id, report_key):
        if not template_id or not report_key:
            return
        with self.transaction(write=True) as db:
            row = db.execute('SELECT payload FROM patterns WHERE id=?', (template_id,)).fetchone()
            if row:
                series = json.loads(row[0]).get('series')
            else:
                series = next((s['id'] for chapter in (1, 2) for s in seed_templates(chapter)
                               if s['id'] == template_id), None)
            if series:
                db.execute('INSERT OR IGNORE INTO wording_use(series,project,report,version_id) VALUES (?,?,?,?)',
                           (series, project_id, report_key, template_id))
