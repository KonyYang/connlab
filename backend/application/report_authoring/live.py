"""Coordinate one project Word with immutable evidence and optimistic editor revisions."""
from dataclasses import asdict, replace
from hashlib import sha256
from uuid import uuid4

from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.application.report_authoring.llcr_projection import changed_dataset_targets
from . import first_report
from .submission import current_issue
from backend.domain.report_authoring import ReportAuthoringConflict as Conflict, ReportSource, report_file_revision

_FAILURES = (OSError, ValueError, CurrentReportFileConflictError)
_CHANGED = 'The project report changed outside ConnLab. Keep your edits and refresh before saving.'
_MISSING = 'The current report is missing or unavailable. Restore its original name and location, check the connection and retry.'


class ReceiptPending(Conflict):
    """A verified installation may only need its database receipt."""


def bound(state):
    return bool(state.live and state.live.get('relative_path'))


def _binding(state, location, path):
    retained = state.live or {}
    if first_report.preparing(state):
        retained = {key: retained[key] for key in ('backups', 'archived_revisions') if key in retained}
    return {**retained, **location.binding(path)}


def latest(state):
    return ReportSource(**state.outputs[-1]['artifact'])


def _same_revision(current_name, prior_name):
    return (report_file_revision(current_name) or 'A') == (report_file_revision(prior_name) or 'A')


def _message(exc):
    if isinstance(exc, FileNotFoundError):
        return _MISSING
    if isinstance(exc, OSError):
        return 'The project file is unavailable. Close Word after saving, check folder access and retry.'
    return str(exc)


class LiveReports:
    def __init__(self, service, *, locate, files, protection, filename, compare, purpose, revision_archive=None):
        self.service = service
        self.repo = service.repository
        self.locate = locate
        self.files = files
        self._project_protection = protection
        self._release_history = {}
        self.filename = filename
        self.compare = compare
        self.purpose = purpose
        self.revision_archive = revision_archive

    def _location(self, state, *, context=None):
        location = self.locate(state.project_id)
        if context is None:
            context = self.service.project_context(state.project_id)
        if location.number != context['dl_number']:
            raise Conflict('The registered report number changed. Check the project folder and LTR.')
        return location

    def completed_deliveries(self, state):
        key = (state.project_id, state.revision)
        if key not in self._release_history:
            self._release_history[key] = self.repo.completed_deliveries(state.project_id) if state.outputs else ()
        return self._release_history[key]

    def release(self, state, *, recovering=False):
        # Immutable delivery metadata is shared within one request/revision.
        # Public submission and project guards are always checked afresh.
        issued = current_issue(state, self.completed_deliveries(state))
        reason = self._project_protection(state.project_id)
        if not recovering and state.delivery and state.delivery.get('status') != 'completed':
            reason = reason or 'Finish the interrupted delivery before editing the report.'
        can_revise = not reason and bound(state) and not first_report.preparing(state)
        if issued and not reason:
            reason = 'This report has been issued. Create a new revision to edit it.'
        return dict(issued=issued, protected=bool(reason), protection_reason=reason, can_revise=can_revise)

    def protection(self, project_id):
        from backend.infrastructure.files.report_revision_archive_receipt import pending_revision_archive
        if pending_revision_archive(self.revision_archive, project_id):
            return 'Reload Report Workbench to recover the unfinished revision archive.'
        # Imported originals protect output targets, not the editable draft.
        # Only formal delivery history can lock the active worksheet revision.
        history = self.repo.completed_deliveries(project_id)
        if not any(item.get('formal_release') is True for item in history):
            return self._project_protection(project_id)
        return self.release(self.repo.get(project_id))['protection_reason']

    def content_migration_required(self, state):
        from .internal_state import is_internal, uses_report_content
        if not is_internal(state) or uses_report_content(state):
            return False
        migration = state.live.get('migration') or {}
        return bool(migration.get('compatibility_reason') or getattr(self.service.assets, 'supports_content', False))

    def require_migrated_content(self, state):
        if self.content_migration_required(state):
            raise Conflict('Migrate the saved report before editing or generating Word. The retained copy is available for review.')

    def require_unlocked(self, state, *, new_revision=False):
        from backend.infrastructure.files.report_revision_archive_receipt import pending_revision_archive
        if pending_revision_archive(self.revision_archive, state.project_id):
            raise Conflict('Reload Report Workbench to recover the unfinished revision archive.')
        release = self.release(state)
        if release['protected'] and not (new_revision and release['can_revise']):
            raise Conflict(release['protection_reason'])

    def require_write(self, state, *, new_revision=False, migrating_content=False):
        self.require_unlocked(state, new_revision=new_revision)
        if not migrating_content:
            self.require_migrated_content(state)

    def _disk(self, state):
        if (state.live or {}).get('internal'):
            source = latest(state)
            return (self.service.assets.path(state.project_id, source),
                    self.service.assets.read(state.project_id, source))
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
        from .internal_state import uses_report_content
        if not uses_report_content(state) and sha256(data).hexdigest() != latest(state).sha256:
            raise Conflict(_CHANGED)
        return path

    def published_state(self, state):
        """Expose the verified Word version to Matrix while the workbench edits a draft."""
        pending = state.live.get('replacement')
        if pending is None:
            return replace(state, outputs=(), base_source_id=None)
        index = next(i for i, item in enumerate(state.outputs) if item['output_id'] == pending['output_id'])
        published = replace(state, live=pending['binding'], outputs=state.outputs[:index + 1],
                            base_source_id=state.outputs[index]['base_source_id'])
        self.ensure_current(published)
        return published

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

    def status(self, state, *, context=None):
        if (state.live or {}).get('internal'):
            from .internal_state import describe
            return describe(self, state)
        result = dict(revision=state.revision, status='blocked', message='', protected=False,
                      busy=False, can_restore_missing=False,
                      file_name=(state.live or {}).get('relative_path', ''))
        try:
            # Reuse only the context of this read response. Commit, poll and
            # file-change checks continue to acquire their own current snapshot.
            result.update(self.release(state))
            location = self._location(state, context=context)
        except _FAILURES as exc:
            return dict(result, status='blocked' if bound(state) else 'folder', message=_message(exc))
        try:
            from backend.infrastructure.files.report_revision_archive_receipt import pending_revision_archive
            if pending_revision_archive(self.revision_archive, state.project_id):
                return dict(result, message='Reload Report Workbench to recover the unfinished revision archive.')
            reason = result['protection_reason']
            if first_report.preparing(state):
                ready = first_report.readiness(self, state, location, context=context)
                result.update(ready)
                if getattr(self.service, 'worksheet', None):
                    from .worksheet_adoption import creation_ticket
                    result['worksheet_review'] = creation_ticket(self.service.worksheet(), state, context=context)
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

    def describe(self, state, *, context=None):
        result = self.status(state, context=context)
        if result.get('internal'):
            return result
        versions, retained_names = [], {}
        current_name = ((state.live.get('replacement') or {}).get('binding') or {}).get('relative_path', result['file_name'])
        for output in reversed(state.outputs):
            item = output['artifact']
            retained_names[output['output_id']] = item['file_name']
            versions.append(dict(output_id=output['output_id'], created_at=item['created_at'],
                                 reason=output.get('live_reason', output['operation'].replace('_', ' ')),
                                 sha256=item['sha256'], file_name=item['file_name'],
                                 can_restore=_same_revision(current_name, item['file_name'])))
        for archive in state.live.get('archived_revisions', ()):
            names = {item['file_name']: item['archive_name'] for item in archive['files']}
            for output in archive['outputs']:
                item = output['artifact']
                versions.append(dict(output_id=output['output_id'], created_at=item['created_at'],
                    reason='Withdrawn revision', sha256=item['sha256'], file_name=item['file_name'], can_restore=False,
                    archive_name=names.get(item['file_name'])))
        for backup in state.live.get('backups', []):
            name = retained_names.get(backup['output_id'])
            versions.append({**backup, 'file_name': name,
                             'can_restore': name is not None and _same_revision(current_name, name)})
        result.update(versions=sorted(versions, key=lambda v: v['created_at'], reverse=True),
                      legacy_purpose=self.purpose(state.project_id), customer_target=None, legacy_source=None,
                      selected_legacy=bool(state.live.get('selected_legacy')))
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

    def _artifact(self, state, path, data, *, content_storage=False):
        if not content_storage:
            self.require_migrated_content(state)
        number = self.service.project_context(state.project_id)['dl_number']
        self.service.inspect_upload(path.name, data, 'original', number)
        artifact = ReportSource(uuid4().hex, 'working_copy', path.name, sha256(data).hexdigest(),
                                len(data), self.service._now(), number)
        from .internal_state import uses_report_content
        if content_storage or uses_report_content(state):
            self.service.assets.stage_report(state.project_id, artifact, data)
        else:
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

    def recover_worksheet(self, state):
        if not (getattr(self.service, 'worksheet', None)
                and (not state.outputs or bound(state) or first_report.preparing(state))):
            return state
        from .worksheet_recovery import recover
        return recover(self, state)

    def sync(self, project_id):
        from .revision_archive import recover
        state = self.repo.get(project_id)
        if (state.live or {}).get('internal'):
            return
        recover(self, state)
        if self.recover_worksheet(state) is not state:
            return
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
                if self.release(state)['protected']:
                    return  # Preserve the protected baseline. Status reports the external change.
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

    def _check_available(self, location, importing=None):
        found, uncertain = self._discover(location)
        if importing and importing.file_name in uncertain:
            original = location.path(importing.file_name)
            if sha256(self.files.read(original)).hexdigest() != importing.sha256:
                raise Conflict('The selected project report changed. Search again.')
            uncertain.remove(importing.file_name)
        if found or uncertain:
            raise Conflict('Other project reports need review. Select the current report or keep older files outside the approval folder and retry.')

    def _new_path(self, state, location, importing=None):
        self._check_available(location, importing)
        context = self.service.project_context(state.project_id)
        info = self.service.read_information(state.project_id, context)
        return location.path(self.filename(info.report))

    def _publish(self, previous, updated, path, location, *, missing=False, importing=None, review='',
                 replace_sha256='', before_commit=None):
        self.require_write(previous)
        previous_sha256 = latest(previous).sha256 if bound(previous) and not missing else None
        artifact = replace(latest(updated), file_name=path.name)
        data = self.service.assets.read(previous.project_id, artifact)
        self.service.inspect_upload(path.name, data, 'original', location.number)
        record = {**updated.outputs[-1], 'artifact': asdict(artifact)}
        binding = _binding(previous, location, path)
        updated = replace(updated, live=binding, outputs=(*updated.outputs[:-1], record))

        journal = None
        incremental = 'incremental_save' in record.get('evidence', {})
        if incremental or (record['operation'] == 'worksheet_update' and record.get('evidence', {}).get('worksheet_rows')):
            journal = self.service.assets.worksheet_publication(previous.project_id, previous.revision)

        verified_install = False

        def write():
            nonlocal verified_install
            expected = previous_sha256
            self.require_write(previous)
            current = self._location(previous)
            if current != location:
                raise Conflict('Project folder changed. Refresh before saving.')
            if first_report.preparing(previous):
                confirmed_path, expected = first_report.verify_create(self, previous, current, review, replace_sha256)
                if confirmed_path != path:
                    raise Conflict('The report name changed. Refresh before creating.')
            elif not bound(previous) and self._new_path(previous, current, importing) != path:
                raise Conflict('Project information changed. Review the report name again.')
            if before_commit:
                before_commit()
            from .wording_workflow import verify_auto_drafts
            verify_auto_drafts(self.service, updated, first=first_report.preparing(previous))
            if journal:
                if incremental:
                    from .incremental_recovery import intent
                    receipt = intent(previous, updated)
                else:
                    from .worksheet_recovery import stage_receipt
                    receipt = stage_receipt(previous, record, binding)
                try:
                    self.files.publish(path, data, expected, location.history,
                                       on_staged=lambda stage: journal.stage(stage, receipt))
                    if incremental:
                        installed = journal.read()
                        if not installed or not journal.installed(path, installed) or self.files.read(path) != data:
                            raise Conflict('Cannot verify the installed report. Keep your edits and check recovery.')
                        verified_install = True
                except _FAILURES as exc:
                    journal.discard_uninstalled(path)
                    if incremental:
                        # A failed readback may follow a successful replacement.
                        # Do not acknowledge failure as a safe retry until reconciled.
                        try:
                            pending = journal.read() is not None
                        except _FAILURES as check_error:
                            raise ReceiptPending('Cannot verify the Word installation. Check recovery.') from check_error
                        if pending:
                            raise ReceiptPending('Word may have been installed. Check the receipt.') from exc
                    raise
            else:
                self.files.publish(path, data, expected, location.history)

        try:
            saved = self.repo.save_with_file(updated, previous.revision, write)
        except Conflict as exc:
            if verified_install:
                raise ReceiptPending('Report transaction interrupted after Word installation. Check the receipt before editing.') from exc
            raise
        if journal:
            journal.clear()
        from .wording_workflow import published_wording
        published_wording(self.service, saved, first=first_report.preparing(previous))
        return saved

    def prepare(self, previous, updated, *, replacing=False, before_commit=None):
        if (previous.live or {}).get('internal'):
            raise Conflict('Use Import published report to start a separate draft.')
        return first_report.remember(self, previous, updated, replacing=replacing, before_commit=before_commit)

    def create(self, project_id, revision, review, replace_sha256='', worksheet_review=''):
        state = self.repo.get(project_id)
        if state.revision != revision:
            raise Conflict(_CHANGED)
        if (state.live or {}).get('internal'):
            raise Conflict('Use Generate Report to create a Word copy.')
        recovered = self.recover_worksheet(state)
        if recovered is not state:
            return recovered
        location = self._location(state)
        path, existing_sha256 = first_report.verify_create(self, state, location, review, replace_sha256)
        updated = state
        original_sha256 = state.live.get('replacement', {}).get('sha256')
        if existing_sha256 and existing_sha256 != original_sha256:
            data = self.files.read(path)
            if sha256(data).hexdigest() != existing_sha256:
                raise Conflict(_CHANGED)
            prior = self._artifact(state, path, data)
            source = replace(prior, role='original', source_id=uuid4().hex,
                             source_locator='Previous project report/' + prior.sha256)
            record = dict(output_id=prior.source_id, artifact=asdict(prior), base_source_id=source.source_id,
                          operation='external_edit', live_reason='Previous project report',
                          status='needs_review', issues=[])
            updated = replace(state, sources=(*state.sources, source),
                              outputs=(*state.outputs[:-1], record, state.outputs[-1]))
        from .worksheet_publish import for_creation
        updated, verify = for_creation(self.service, updated, path, worksheet_review, replacing=bool(existing_sha256))
        return self._publish(state, updated, path, location, review=review, replace_sha256=replace_sha256,
                             before_commit=verify)

    def commit(self, updated, expected_revision, *, before_commit=None):
        previous = self.repo.get(updated.project_id)
        if previous.revision != expected_revision:
            raise Conflict(_CHANGED)
        if (previous.live or {}).get('internal'):
            from .internal_state import persist
            output = updated.outputs[-1]
            if output.get('parent_output_id') != latest(previous).source_id:
                raise Conflict('This edit belongs to a different internal version.')
            record = dict(output, artifact=dict(output['artifact'], file_name=latest(previous).file_name))
            return persist(self, previous, replace(updated, outputs=(*updated.outputs[:-1],record)),
                           output['operation'].replace('_',' ').capitalize(), check=before_commit)
        location = self._location(previous)
        if bound(previous) or first_report.preparing(previous):
            if updated.outputs[-1].get('parent_output_id') != previous.outputs[-1]['output_id']:
                raise Conflict('Use Replace report and confirm the replacement before changing this report.')
            if first_report.preparing(previous):
                return self.prepare(previous, updated, before_commit=before_commit)
            path = self.ensure_current(previous)
        else:
            if previous.outputs:
                raise Conflict('Choose how to continue the retained report first.')
            path = self._new_path(previous, location)
        return self._publish(previous, updated, path, location, before_commit=before_commit)

    def select(self, state, context, source, confirm_replace):
        if (state.live or {}).get('internal'):
            raise Conflict('Use Import published report to start a separate draft.')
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
        if (state.live or {}).get('internal'):
            from .internal_output import verify_output
            if self.release(state)['protected'] or self.content_migration_required(state):
                item, data = self.service.output_content(state.project_id, latest(state).source_id)
                return self.service.assets.open_preview(state.project_id, item, data)
            path = verify_output(self, state, allow_working_copy=True)
            return self.files.open_editable(path)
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
            from .revision_archive import archived_outputs
            if not any(item['output_id'] == output_id for item in (*state.outputs, *archived_outputs(state))):
                raise ValueError('Select a retained report version.')
            artifact, data = self.service.output_content(project_id, output_id)
            self.service.assets.open_preview(project_id, artifact, data)
            return
        if state.live.get('internal'):
            raise Conflict('Use internal version history or Generate Report.')
        location = self._location(state)
        if first_report.preparing(state):
            if action != 'restore':
                raise Conflict('Create the project report before using this action.')
            version = next((item for item in state.outputs if item['output_id'] == output_id), None)
            if version is None:
                raise ValueError('Select a retained report version.')
            artifact, data = self.service.output_content(project_id, output_id)
            current_name = (state.live.get('replacement') or {}).get('binding', {}).get('relative_path')
            path = location.path(latest(state).file_name)
            if current_name and not _same_revision(current_name, artifact.file_name):
                raise Conflict('Open earlier report revisions from Version history. Restore is available within the current revision.')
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
            entry = dict(output_id=artifact.source_id, sha256=artifact.sha256, file_name=artifact.file_name,
                         reason='Manual backup', created_at=self.service._now())
            backups = [b for b in backups if b['sha256'] != artifact.sha256]
            return self.repo.save(replace(state, live={**state.live, 'backups': [entry, *backups]}), revision)
        if action == 'restore':
            version = next((item for item in state.outputs if item['output_id'] == output_id), None)
            if version is None:
                raise ValueError('Select a retained report version.')
            artifact, data = self.service.output_content(project_id, output_id)
            if not _same_revision(path.name, artifact.file_name):
                raise Conflict('Open earlier report revisions from Version history. Restore is available within the current revision.')
            if not missing and artifact.sha256 == latest(state).sha256:
                return state
            updated = self._restore(state, path, version, data)
            return self._publish(state, updated, path, location, missing=missing)
        raise ValueError('Unknown report action.')
