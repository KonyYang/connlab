"""Discover verified reports, then explicitly retain a snapshot for the existing report workflows."""
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import PurePosixPath, PureWindowsPath
import re
from unicodedata import normalize

from backend.application.report_authoring.inventory import describe_candidate
from backend.application.report_authoring.purpose_history import NON_REPORT
from backend.domain.report_authoring import ReportAuthoringConflict


_CHANGED = 'The report or its location changed. Search again and select the current file.'
_EXCLUDED = re.compile(
    r'(?:^|[^a-z0-9])(?:history|archive[s]?|backup[s]?|bak|obsolete|superseded|'
    r'tmp|trash|recycle|old versions?|interim reports?)(?:$|[^a-z0-9])|备份|備份|历史|歷史|作废|旧版|临时', re.I)
_CUSTOMER = re.compile(r'(?:^|[^a-z0-9])(?:customer|external report)(?:$|[^a-z0-9])|客户|客戶', re.I)


def _excluded(path, for_purpose):
    return _EXCLUDED.search(path) or (not for_purpose and _CUSTOMER.search(path))


def _eligible(relative, *, for_purpose=False):
    path = PurePosixPath(relative)
    return (path.suffix.casefold() == '.docx' and not path.name.startswith(('~', '.'))
            and describe_candidate(relative)['status'] == 'candidate'
            and not _excluded(relative, for_purpose)
            and (for_purpose or not re.search(r'-CR(?:[^a-z0-9]|$)|_CR\.docx$', path.name, re.I))
            and (not for_purpose or not NON_REPORT.search(path.name)))


def _digest(*parts):
    return sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def _compact(value):
    return ''.join(c for c in normalize('NFKC', value).casefold() if c.isalnum())


class ReportCandidates:
    def __init__(self, authoring, catalog, word):
        self.authoring = authoring
        self.catalog = catalog
        self.word = word

    def _entries(self, project_id, scope, *, for_purpose=False):
        rows, warnings = [], []
        if scope == 'project':
            scan = self.authoring.inventory.scan(project_id)
            if not scan['available']:
                return [], [scan['reason']]
            warnings.extend(scan['warnings'])
            for item in scan['items']:
                relative = item['relative_path']
                if item['status'] == 'candidate' and _eligible(relative):
                    rows.append(dict(origin='project', relative=relative, title='', root=scan['root_token'],
                                     version=item['file_token'], modified=item['modified_ns']))
        else:
            for entry in self.catalog.catalog():
                if not entry.get('indexed_available'):
                    continue
                folder = entry['folder_path']
                if PureWindowsPath(folder).name.casefold() == 'temp' or _excluded(PureWindowsPath(folder).name, for_purpose):
                    continue
                for item in self.catalog.indexed_files(entry['key']):
                    relative = item['relative_path']
                    if _eligible(relative, for_purpose=for_purpose):
                        rows.append(dict(origin=entry['source'], relative=relative, title=entry['title'] or '',
                                         number=entry['number'] or '', root=folder, key=entry['key']))
            if not rows:
                warnings.append('No indexed report candidates. Check the configured folders and refresh the library index.')
        for row in rows:
            row['id'] = _digest(project_id, scope, row['origin'], row.get('key'), row['root'], row['relative'])
        return rows, warnings

    def purposes(self, project_id, query, offset):
        """Rank metadata first. The client also searches the extracted body and translated terms."""
        self.authoring.project_context(project_id)
        rows, _ = self._entries(project_id, 'library', for_purpose=True)
        terms = [_compact(term) for term in query.split()]

        def priority(row):
            label = ' '.join((row['number'], row['title'], row['relative']))
            indexed = _compact(re.sub(r'\bt[ -]?rise\b', 'temperature rise', label, flags=re.I))
            return (sum(term not in indexed for term in terms), 'report' not in indexed,
                    row['relative'].casefold(), row['id'])

        rows.sort(key=priority)
        items, skipped = [], 0
        page = rows[offset:offset + 12]
        for row in page:
            try:
                item = self.word.purpose(row['root'], row['relative'])
                items.append(dict(item, title=row['title']))
            except (OSError, ValueError):
                skipped += 1
        cursor = offset + len(page)
        return dict(items=items, total=len(rows), skipped=skipped,
                    next_offset=cursor if cursor < len(rows) else None)

    def _inspect(self, project_id, row, *, need_text=False, fresh=False):
        relative = row['relative']
        name = PurePosixPath(relative).name
        if row['origin'] == 'project':
            version = row['version']
            modified = datetime.fromtimestamp(int(row['modified']) / 1e9, timezone.utc).isoformat()

            def read():
                return self.authoring.inventory.read_selected(project_id, root_token=row['root'],
                    relative_path=relative, file_token=version)['content']
        else:
            version, modified = self.word.version(row['root'], relative)

            def read():
                return self.word.read(row['root'], relative, version)

        key = _digest(row['id'], version)
        number, digest, text, content = self.word.inspect(key, name, read, need_text=need_text, fresh=fresh)
        return dict(candidate_id=row['id'] + '.' + _digest(key, digest), origin=row['origin'],
                    file_name=name, relative_path=relative, report_number=number,
                    title=row['title'], modified_at=modified), text, content

    def search(self, project_id, scope, *, product_series, test_type, standard, report_number, offset, limit):
        _, context = self.authoring.state(project_id)
        number = _compact(context['dl_number'] if scope == 'project' else report_number)
        if scope == 'project' and not number:
            return dict(items=[], total=0, next_offset=None, warnings=['Confirm the report number first.'])
        rows, warnings = self._entries(project_id, scope)
        terms = [_compact(term) for field in (product_series, test_type, standard) for term in field.split()]

        def metadata(row):
            folder = PureWindowsPath(row['root']).name if scope == 'library' else ''
            return _compact(' '.join((folder, row['title'], row['relative'])))

        def priority(row):
            text = metadata(row)
            return (bool(number and number not in text and number not in _compact(row.get('number', ''))),
                    sum(term not in text for term in terms), 'report' not in text, row['relative'].casefold(), row['id'])

        rows.sort(key=priority)
        items, skipped = [], 0
        cursor = min(offset, len(rows))
        # Bound actual inspections, including misses. An empty page can still have another cursor.
        for row in rows[cursor:cursor + 40]:
            cursor += 1
            indexed = metadata(row)
            missing = [term for term in terms if term not in indexed]
            try:
                item, text, _ = self._inspect(project_id, row, need_text=bool(missing))
            except (OSError, ValueError):
                skipped += 1
                continue
            actual = item['report_number']
            if scope == 'project' and actual.casefold() != context['dl_number'].casefold():
                continue
            if number not in _compact(actual):
                continue
            body = _compact(text or '')
            if all(term in body for term in missing):
                items.append(item)
                if len(items) == limit:
                    break
        if skipped:
            warnings.append(f'{skipped} Word file(s) could not be verified as available internal reports.')
        return dict(items=items, warnings=warnings, total=len(rows), next_offset=cursor if cursor < len(rows) else None)

    def retain(self, project_id, scope, candidate_id, expected_revision, for_content_review=False):
        from .internal_state import uses_report_content

        current, context = self.authoring._editable(project_id, expected_revision)
        rows, _ = self._entries(project_id, scope)
        row = next((row for row in rows if row['id'] == candidate_id.partition('.')[0]), None)
        if row is None:
            raise ReportAuthoringConflict(_CHANGED)
        try:
            item, _, content = self._inspect(project_id, row, fresh=True)
        except (OSError, ValueError) as exc:
            raise ReportAuthoringConflict(_CHANGED) from exc
        if item['candidate_id'] != candidate_id:
            raise ReportAuthoringConflict(_CHANGED)
        if for_content_review or (scope == 'library' and uses_report_content(current)):
            source = self.authoring.review_reference(project_id, file_name=item['file_name'], content=content,
                                                     expected_revision=expected_revision)
            return dict(source_id=source.source_id, revision=expected_revision)
        if scope == 'project':
            if item['report_number'].casefold() != context['dl_number'].casefold():
                raise ReportAuthoringConflict(_CHANGED)
            role, locator = 'original', row['relative']
        else:
            role = 'layout_reference'
            locator = f"{row['origin']}/{PureWindowsPath(row['root']).name}/{row['relative']}"
        state = self.authoring.add_source(project_id, role=role, file_name=item['file_name'], content=content,
                                          source_locator=locator, expected_revision=expected_revision)
        source = next(source for source in reversed(state.sources)
                      if source.role == role and source.source_locator == locator and source.file_name == item['file_name'])
        return dict(source_id=source.source_id, revision=state.revision)
