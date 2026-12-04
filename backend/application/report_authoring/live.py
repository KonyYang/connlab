"""Coordinate one project Word with immutable evidence and optimistic editor revisions."""
from dataclasses import asdict, replace
from hashlib import sha256
import re
from uuid import uuid4

from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.application.report_authoring.llcr_projection import changed_dataset_targets
from backend.application.report_authoring.report_candidates import _eligible
from . import first_report
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict, ReportSource

_FAILURES = (OSError, ValueError, CurrentReportFileConflictError)
_CHANGED = 'The project report changed outside ConnLab. Keep your edits and refresh before saving.'
_MISSING = 'The current report is missing. If you renamed it in the project folder, relink it here. Otherwise check its original name and location.'
_REVISION_TAG = re.compile(r'(?:^|[ ._-])rev(?:ision)?[ ._-]*([A-Z])(?=$|[ ._-])', re.I | re.ASCII)


def _file_revision(path):
    matches = _REVISION_TAG.findall(path.stem)
    return matches[0].upper() if len(matches) == 1 else None


def bound(state):
    return bool(state.live and state.live.get('relative_path'))


def _binding(state, location, path):
    retained = {} if first_report.preparing(state) else (state.live or {})
    return {**retained, **location.binding(path)}


def latest(state):
    return ReportSource(**state.outputs[-1]['artifact'])


def _message(exc):
    if isinstance(exc, FileNotFoundError):
        return _MISSING
    if isinstance(exc, OSError):
        return 'The project file is unavailable. Close Word after saving, check folder access and retry.'
    return str(exc)


class LiveReports:
    def __init__(self, service, *, locate, files, protection, filename, compare, purpose, read_revisions):
        self.service = service
        self.repo = service.repository
        self.locate = locate
        self.files = files
        self.protection = protection
        self.filename = filename
        self.compare = compare
        self.purpose = purpose
        self.read_revisions = read_revisions

    def _location(self, state):
        location = self.locate(state.project_id)
        if location.number != self.service.project_context(state.project_id)['dl_number']:
            raise Conflict('The registered report number changed. Check the project folder and LTR.')
        return location

    def require_write(self, state):
        reason = self.protection(state.project_id)
        if reason:
            raise Conflict(reason)
        if state.delivery and state.delivery.get('status') != 'completed':
            raise Conflict('Finish the interrupted delivery before editing the report.')

    def _disk(self, state):
        location = self._location(state)
        path = location.bound(state.live)
        try:
            return path, self.files.read(path)
        except OSError as exc:
            raise Conflict(_message(exc)) from exc

    def ensure_current(self, state):
        if not bound(state):
            return
        path, data = self._disk(state)
        if sha256(data).hexdigest() != latest(state).sha256:
            raise Conflict(_CHANGED)
        return path

    @staticmethod
    def _require_missing(path):
        try:
            path.lstat()
        except FileNotFoundError:
            return
        raise Conflict('The original report is available. Check again to continue with it.')

    def _relink_location(self, state):
        if not bound(state) or not state.outputs:
            raise Conflict('There is no connected project report to relink.')
        self.require_write(state)
        location = self._location(state)
        self._require_missing(location.bound(state.live))
        return location

    def _known_revision(self, state, location):
        level = _file_revision(location.bound(state.live))
        if level:
            return level
        levels = self.read_revisions(self.service.assets.read(state.project_id, latest(state)))
        return levels[-1] if levels and tuple(sorted(levels)) == levels else None

    def _relink_candidate(self, state, location, old_level, name):
        path = location.path(name)
        if not _eligible(name):
            raise ValueError('Choose an internal Word report in the registered project folder.')
        expected = latest(state)
        level = _file_revision(path)
        later = bool(old_level and level and level > old_level)
        try:
            if not later and path.stat().st_size != expected.size_bytes:
                raise Conflict('Choose the same report or a later version recorded in Chapter 8.')
            data = self.files.read(path)
        except FileNotFoundError as exc:
            raise Conflict('The selected Word file moved or was renamed again. Search again.') from exc
        checksum = sha256(data).hexdigest()
        if checksum == expected.sha256 and (not level or level == old_level):
            kind = 'renamed'
        else:
            levels = self.read_revisions(data) if later else ()
            if (not levels or levels[-1] != level or old_level not in levels[:-1]
                    or tuple(sorted(levels)) != levels):
                raise Conflict('The filename must match a later revision in Chapter 8, including the previous revision record.')
            kind = 'revision'
        self.service.inspect_upload(path.name, data, 'original', location.number)
        return path, data, dict(file_name=path.name, revision=level or old_level, kind=kind, sha256=checksum)

    def _relink_candidates(self, state, location):
        old_level = self._known_revision(state, location)
        candidates = []
        for item in sorted(location.folder.iterdir(), key=lambda path: path.name.casefold()):
            try:
                candidates.append(self._relink_candidate(state, location, old_level, item.name))
            except _FAILURES:
                continue  # A candidate that cannot be verified is never offered.
            if len(candidates) > 1:
                raise Conflict('More than one report matches. Keep only the current internal report in the project folder and check again.')
        self._require_missing(location.bound(state.live))
        return candidates

    def relink_candidates(self, project_id, revision):
        state = self.repo.get(project_id)
        if state.revision != revision:
            raise Conflict(_CHANGED)
        location = self._relink_location(state)
        return [candidate for _, _, candidate in self._relink_candidates(state, location)]

    def relink(self, project_id, revision, name, checksum):
        state = self.repo.get(project_id)
        if state.revision != revision:
            raise Conflict(_CHANGED)
        location = self._relink_location(state)
        path = location.path(name)

        def verified_selection():
            found = self._relink_candidates(state, location)
            if not found or found[0][0].name != name or found[0][2]['sha256'] != checksum:
                raise Conflict('The selected report changed or could not be verified. Check the filename and revision, then search again.')
            return found[0][1:]

        data, candidate = verified_selection()
        if candidate['sha256'] == latest(state).sha256:
            output = {**state.outputs[-1], 'artifact': asdict(replace(latest(state), file_name=path.name))}
            updated = replace(state, outputs=(*state.outputs[:-1], output))
        else:
            updated = self._external(state, path, data, 'Relinked to revision ' + candidate['revision'])
        # Old delivery receipts refer to the previous path and stay in history.
        updated = replace(updated, live=_binding(state, location, path), delivery=None)

        def verify_selection():
            if self._relink_location(state) != location:
                raise Conflict('The project folder changed. Check again before relinking.')
            verified_selection()

        return self.repo.save_with_file(updated, revision, verify_selection)

    def _discover(self, location):
        return location.candidates(self.files.read, self.service.inspect_upload)

    def _unbound_status(self, state, candidates, uncertain):
        if state.outputs:
            return 'legacy', ('A previous ConnLab report is retained. Choose the project file to continue, '
                              'or move the retained content into an empty report location. Both versions remain available.')
        if candidates or uncertain:
            return 'choose', ('Check the existing project reports and select the correct file. '
                              'No file has been replaced.' + (' Check ' + ', '.join(uncertain) +
                              '. Selecting a legacy file creates a formally named report and keeps the original. '
                              'Keep older reports outside the approval folder before submission. '
                              'If a file cannot be identified, verify it in Word or set it aside and retry.' if uncertain else ''))
        return 'new', ''

    def status(self, state):
        result = dict(revision=state.revision, status='blocked', message='', protected=False,
                      busy=False, can_restore_missing=False,
                      file_name=(state.live or {}).get('relative_path', ''))
        try:
            location = self._location(state)
        except _FAILURES as exc:
            return dict(result, status='blocked' if bound(state) else 'folder', message=_message(exc))
        try:
            reason = self.protection(state.project_id)
            result['protected'] = bool(reason)
            if first_report.preparing(state):
                ready = first_report.readiness(self, state, location)
                result.update(ready)
                if reason:
                    result.update(message=reason, can_create=False)
                return result
            if bound(state):
                try:
                    location.bound(state.live).stat()
                except FileNotFoundError:
                    return dict(result, message=_MISSING, can_restore_missing=not reason)
                path, content = self._disk(state)
                if sha256(content).hexdigest() != latest(state).sha256:
                    return dict(result, status='changed', message=_CHANGED)
                result['busy'] = self.files.busy(path)
                notice = 'Word is using this report. Save and close it before saving in ConnLab.' if result['busy'] else ''
                return dict(result, status='current', message=reason or notice)
            status, message = self._unbound_status(state, *self._discover(location))
            return dict(result, status=status, message=reason or message)
        except _FAILURES as exc:
            return dict(result, message=_message(exc))

    def describe(self, state):
        result = self.status(state)
        versions = []
        for output in reversed(state.outputs):
            item = output['artifact']
            versions.append(dict(output_id=output['output_id'], created_at=item['created_at'],
                                 reason=output.get('live_reason', output['operation'].replace('_', ' ')),
                                 sha256=item['sha256']))
        for backup in state.live.get('backups', []):
            versions.append(backup)
        result.update(versions=sorted(versions, key=lambda v: v['created_at'], reverse=True),
                      legacy_purpose=self.purpose(state.project_id), customer_target=None, legacy_source=None)
        if result['status'] in ('new', 'preparing'):
            try:
                old = self.service.sections.current_source(state.project_id)
                if old.status == 'ready' and old.mode != 'official' and old.file_path and old.file_sha256:
                    result['legacy_source'] = dict(file_name=old.file_path.name, source_sha256=old.file_sha256,
                                                   source_mode=old.mode)
            except _FAILURES:
                result['message'] = 'Earlier reports could not be checked. Choose a local file if you need one.'
        if bound(state) and result['status'] == 'current':
            result['customer_target'] = self.service.delivery.customer_target(state)
        return result

    def _artifact(self, state, path, data):
        number = self.service.project_context(state.project_id)['dl_number']
        self.service.inspect_upload(path.name, data, 'original', number)
        artifact = ReportSource(uuid4().hex, 'working_copy', path.name, sha256(data).hexdigest(),
                                len(data), self.service._now(), number)
        self.service.assets.retain(state.project_id, artifact, data)
        return artifact

    def _external(self, state, path, data, reason):
        artifact = self._artifact(state, path, data)
        old = state.outputs[-1]
        self.service.assets.read(state.project_id, latest(state))
        before = self.service.assets.path(state.project_id, latest(state))
        after = self.service.assets.path(state.project_id, artifact)
        context = self.service.project_context(state.project_id)
        evidence = self.compare(before, after, context['steps'])
        changed = set(evidence.get('changed_measurements', []))
        targets = [item['target'] for item in state.results if item['result_id'] in changed]
        targets.extend(changed_dataset_targets(self.service, state, context, after, latest(state).sha256))
        retired = evidence['matrix_invalidated_steps']
        for target in targets:
            step = {key: target[key] for key in ('group_label', 'step_token')}
            if step not in retired:
                retired.append(step)
        record = dict(output_id=artifact.source_id, artifact=asdict(artifact), base_source_id=state.base_source_id,
                      parent_output_id=old['output_id'], operation='external_edit', live_reason=reason,
                      status='needs_review', issues=old.get('issues', []), evidence=evidence)
        return replace(state, outputs=(*state.outputs, record))

    def _attach(self, state, location, path, data, source=None):
        binding = _binding(state, location, path)

        def verify_selection():
            if self._location(state) != location or self.files.read(path) != data:
                raise Conflict(_CHANGED)

        if state.outputs and latest(state).sha256 == sha256(data).hexdigest():
            record = {**state.outputs[-1], 'artifact': asdict(replace(latest(state), file_name=path.name))}
            updated = replace(state, live=binding, outputs=(*state.outputs[:-1], record))
            return self.repo.save_with_file(updated, state.revision, verify_selection)
        artifact = self._artifact(state, path, data)
        if source is None:
            source = replace(artifact, source_id=uuid4().hex, role='original',
                             source_locator=path.relative_to(location.folder.parent).as_posix())
            state = replace(state, sources=(*state.sources, source))
        record = self.service._base_record(state, self.service.project_context(state.project_id), source, artifact, [])
        record['live_reason'] = 'Existing project report'
        updated = replace(state, live=binding, base_source_id=source.source_id, outputs=(*state.outputs, record))
        return self.repo.save_with_file(updated, state.revision, verify_selection)

    def sync(self, project_id):
        state = self.repo.get(project_id)
        if state.live is None:
            state = self.repo.save(replace(state, live={}), state.revision)
        if first_report.preparing(state):
            return
        if bound(state):
            try:
                path, data = self._disk(state)
            except _FAILURES:
                return  # describe reports a missing, inaccessible or redirected location.
            if sha256(data).hexdigest() != latest(state).sha256:
                updated = self._external(state, path, data, 'Saved outside ConnLab')
                if self.files.read(path) != data:
                    raise Conflict('Word is still saving. Retry when the file is stable.')
                self.repo.save(updated, state.revision)
            return
        try:
            location = self._location(state)
        except _FAILURES:
            return  # describe exposes the folder action even before registration.
        found, uncertain = self._discover(location)
        if len(found) == 1 and not uncertain:
            path, data = found[0]
            if not state.outputs or latest(state).sha256 == sha256(data).hexdigest():
                self._attach(state, location, path, data)

    def _new_path(self, state, location, importing=None):
        found, uncertain = self._discover(location)
        if importing and importing.file_name in uncertain:
            original = location.path(importing.file_name)
            if sha256(self.files.read(original)).hexdigest() != importing.sha256:
                raise Conflict('The selected project report changed. Search again.')
            uncertain.remove(importing.file_name)
        if found or uncertain:
            raise Conflict('Other project reports need review. Select the current report or keep older files outside the approval folder and retry.')
        context = self.service.project_context(state.project_id)
        info = self.service.read_information(state.project_id, context)
        return location.path(self.filename(info.report))

    def _publish(self, previous, updated, path, location, *, missing=False, importing=None, review=''):
        self.require_write(previous)
        expected = latest(previous).sha256 if bound(previous) and not missing else None
        artifact = replace(latest(updated), file_name=path.name)
        data = self.service.assets.read(previous.project_id, artifact)
        self.service.inspect_upload(path.name, data, 'original', location.number)
        record = {**updated.outputs[-1], 'artifact': asdict(artifact)}
        binding = _binding(previous, location, path)
        updated = replace(updated, live=binding, outputs=(*updated.outputs[:-1], record))

        def write():
            self.require_write(previous)
            current = self._location(previous)
            if current != location:
                raise Conflict('Project folder changed. Refresh before saving.')
            if first_report.preparing(previous):
                if first_report.verify_create(self, previous, current, review) != path:
                    raise Conflict('The report name changed. Refresh before creating.')
            elif not bound(previous) and self._new_path(previous, current, importing) != path:
                raise Conflict('Project information changed. Review the report name again.')
            if missing and any(self._discover(current)):
                raise Conflict('A project report is already present. Relink it instead of restoring another file.')
            self.files.publish(path, data, expected, location.history)

        return self.repo.save_with_file(updated, previous.revision, write)

    def prepare(self, previous, updated):
        return first_report.remember(self, previous, updated)

    def create(self, project_id, revision, review):
        state = self.repo.get(project_id)
        if state.revision != revision:
            raise Conflict(_CHANGED)
        location = self._location(state)
        path = first_report.verify_create(self, state, location, review)
        return self._publish(state, state, path, location, review=review)

    def replace_prepared_base(self, previous, updated):
        if first_report.preparing(previous):
            return self.prepare(previous, updated)
        if not bound(previous):
            raise Conflict('Connect the current report before replacing it.')
        path = self.ensure_current(previous)
        return self._publish(previous, updated, path, self._location(previous))

    def commit(self, updated, expected_revision):
        previous = self.repo.get(updated.project_id)
        if previous.revision != expected_revision:
            raise Conflict(_CHANGED)
        location = self._location(previous)
        if bound(previous) or first_report.preparing(previous):
            if updated.outputs[-1].get('parent_output_id') != previous.outputs[-1]['output_id']:
                raise Conflict('Use Replace report and confirm the replacement before changing this report.')
            if first_report.preparing(previous):
                return self.prepare(previous, updated)
            path = self.ensure_current(previous)
        else:
            if previous.outputs:
                raise Conflict('Choose how to continue the retained report first.')
            path = self._new_path(previous, location)
        return self._publish(previous, updated, path, location)

    def select(self, state, context, source, confirm_replace):
        if source.role != 'original':
            raise ValueError('Use Similar report to review historical material before importing it.')
        location = self._location(state)
        data = self.service.assets.read(state.project_id, source)
        selected = location.selected(source)
        preparing = first_report.preparing(state)
        if preparing:
            self.require_write(state)
            first_report.check_folder(state, location)
            if not confirm_replace:
                raise Conflict('Confirm switching reports. Your current edits will remain in version history.')
        if selected is not None and self.files.read(selected) != data:
            raise Conflict('The selected project report changed. Search again.')
        if bound(state):
            path = self.ensure_current(state)
            if latest(state).sha256 == source.sha256:
                return state
            if not confirm_replace:
                raise Conflict('Confirm replacement of the current report. Its previous contents will be retained.')
        else:
            # A manual picker can select the same existing file without supplying a path.
            found, uncertain = self._discover(location)
            matches = [(p, b) for p, b in found if b == data and p.name == source.file_name]
            if len(matches) == 1:
                return self._attach(state, location, *matches[0], source)
            path = location.path(source.file_name) if preparing else self._new_path(state, location, source)
            if preparing and source.file_name in uncertain:
                if self.files.read(path) != data:
                    raise Conflict('The selected project report changed. Search again.')
                accepted = dict(name=path.name, sha256=source.sha256)
                state = replace(state, live={**state.live, 'selected_legacy': accepted})
        artifact = self._artifact(state, path, data)
        record = self.service._base_record(state, context, source, artifact, [])
        record['live_reason'] = 'Replaced report' if bound(state) else 'Imported report'
        updated = replace(state, base_source_id=source.source_id, outputs=(*state.outputs, record))
        if preparing:
            return self.prepare(state, updated)
        return self._publish(state, updated, path, location, importing=source)

    def open(self, state):
        self.require_write(state)
        path = self.ensure_current(state)
        if not path:
            raise Conflict('Connect the project report before opening it in Word.')
        self.files.open_editable(path)

    def _restore(self, state, path, version, data):
        reason = 'Restored ' + version['artifact']['created_at']
        if version['base_source_id'] == state.base_source_id:
            updated = self._external(state, path, data, reason)
            record = updated.outputs[-1]
            record['issues'] = list(dict.fromkeys([*record['issues'], *version.get('issues', [])]))
        else:
            # Crossing a replacement boundary must not inherit decisions from the displaced report.
            source = self.service._source(state, version['base_source_id'])
            artifact = self._artifact(state, path, data)
            context = self.service.project_context(state.project_id)
            record = self.service._base_record(state, context, source, artifact, version.get('issues', []))
            record['live_reason'] = reason
            updated = replace(state, base_source_id=source.source_id, outputs=(*state.outputs, record))
        record.setdefault('evidence', {})['restored_output_id'] = version['output_id']
        return updated

    def action(self, project_id, action, revision, output_id):
        state = self.repo.get(project_id)
        if state.revision != revision or state.live is None:
            raise Conflict(_CHANGED)
        if action == 'preview':
            if not any(item['output_id'] == output_id for item in state.outputs):
                raise ValueError('Select a retained report version.')
            artifact, data = self.service.output_content(project_id, output_id)
            self.service.assets.open_preview(project_id, artifact, data)
            return
        location = self._location(state)
        if first_report.preparing(state):
            if action != 'restore':
                raise Conflict('Create the project report before using this action.')
            version = next((item for item in state.outputs if item['output_id'] == output_id), None)
            if version is None:
                raise ValueError('Select a retained report version.')
            _, data = self.service.output_content(project_id, output_id)
            path = location.path(latest(state).file_name)
            return self.prepare(state, self._restore(state, path, version, data))
        if action == 'migrate':
            if bound(state) or not state.outputs:
                raise Conflict('Choose an unconnected retained report first.')
            return self._publish(state, state, self._new_path(state, location), location)
        if not bound(state):
            raise Conflict('Connect the project report first.')
        path = location.bound(state.live)
        missing = False
        if action == 'restore':
            try:
                path.stat()
            except FileNotFoundError:
                missing = True
        if not missing:
            self.ensure_current(state)
        if action == 'folder':
            return self.files.show_in_folder(path)
        self.require_write(state)
        if action == 'backup':
            artifact = latest(state)
            self.files.backup(path, artifact.sha256, location.history)
            backups = list(state.live.get('backups', []))
            entry = dict(output_id=artifact.source_id, sha256=artifact.sha256,
                         reason='Manual backup', created_at=self.service._now())
            backups = [b for b in backups if b['sha256'] != artifact.sha256]
            return self.repo.save(replace(state, live={**state.live, 'backups': [entry, *backups]}), revision)
        if action == 'restore':
            version = next((item for item in state.outputs if item['output_id'] == output_id), None)
            if version is None:
                raise ValueError('Select a retained report version.')
            artifact, data = self.service.output_content(project_id, output_id)
            current_level = _file_revision(path)
            retained_level = _file_revision(path.with_name(artifact.file_name))
            if current_level and retained_level and current_level != retained_level:
                raise Conflict('This version has a different revision level. Open it from Version history for reference.')
            if not missing and artifact.sha256 == latest(state).sha256:
                return state
            updated = self._restore(state, path, version, data)
            return self._publish(state, updated, path, location, missing=missing)
        raise ValueError('Unknown report action.')
