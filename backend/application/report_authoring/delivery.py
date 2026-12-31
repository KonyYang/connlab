"""Exact-version delivery review and explicit save, not laboratory release authority."""
from dataclasses import asdict, replace
from hashlib import sha256
import json
import logging
from pathlib import Path
from uuid import uuid4
from urllib.parse import quote
from zipfile import BadZipFile
from lxml.etree import XMLSyntaxError

from .delivery_scope import resolve_delivery_scope, step_key
from .equipment_review import equipment_advisory
from .worksheet_coverage import stamp as worksheet_stamp
from .chapters import conclusion_status, unfilled_variables
from .interim_output import prepare_interim_preview, retained_interim_preview
from .submission import guard_issued_target
from . import consistency
from .release_consistency import ReleaseCopy, release_differences
from backend.infrastructure.office.customer_content_review import is_internal_report
from backend.infrastructure.office.report_authoring.chapters import WordChapters
from backend.infrastructure.office.report_authoring.word_headers import WordHeaders
from .project_information import last_sync
from .photo_evidence import photo_dependencies
from .document_review import _region_history
from .internal_state import migrated_layout_origin, uses_report_content
from backend.infrastructure.office.report_authoring.interim_scope import interim_word_issues
from backend.infrastructure.office.office_protected_document_gateway import OfficeProtectedDocumentError

from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.domain.report_authoring import ReportAuthoringConflict, ReportSource

logger = logging.getLogger(__name__)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


class ReportDelivery:
    def __init__(self, authoring, workspace, receipts, files):
        self.authoring, self.workspace, self.receipts, self.files = authoring, workspace, receipts, files
        self._interim_checks = {}

    def customer_target(self, state):
        if not (state.live or {}).get('relative_path') or state.live.get('internal'):
            return None
        try:
            snapshot = self.workspace.live_snapshot(state.project_id, state.live['relative_path'])
            target = snapshot['items'][1]
            if target['current']:
                return dict(file_name=Path(target['target']).name, sha256=target['old_sha256'])
        except (ValueError, LookupError, OSError, RuntimeError):
            # Discovery must not block editing. Generation checks the destination again and reports failures.
            logger.info('Customer destination unavailable for %s', state.project_id, exc_info=True)
        return None

    def _customer_snapshot(self, state):
        relative_path = (state.live or {}).get('relative_path')
        if not relative_path:
            raise ReportAuthoringConflict('Connect the current project report before generating a customer report.')
        try:
            if state.live.get('internal'):
                from .internal_output import verify_output
                relative_path = verify_output(self.authoring.live, state).name
            snapshot = self.workspace.live_snapshot(state.project_id, relative_path)
        except CurrentReportFileConflictError as exc:
            raise ReportAuthoringConflict('Check the project report files and review the destination again.') from exc
        if state.live.get('internal') and snapshot['items'][0]['old_sha256'] != state.live['generation']['sha256']:
            raise ReportAuthoringConflict('The generated report changed while checking the delivery destination.')
        return snapshot

    @staticmethod
    def _customer_destination(snapshot, basis=None):
        target = snapshot['items'][-1]
        review = {'authority': snapshot['authority_sha256'], 'target': target}
        if basis is not None:
            review['basis'] = basis
        return {
            'file_name': Path(target['target']).name,
            'existing_sha256': target['old_sha256'],
            'token': digest(review),
        }

    def _ordinary_customer_snapshot(self, state):
        if not uses_report_content(state):
            return self._customer_snapshot(state)
        return self.workspace.customer_snapshot(state.project_id, state.outputs[-1]['artifact']['file_name'])

    def customer_destination(self, state, basis=None):
        return self._customer_destination(self._ordinary_customer_snapshot(state), basis)

    def _check_customer_results(self, state, customer):
        from .current_projection import result_identity

        # Editing Chapter 6 leaves the parent layout ID unchanged.
        if 'result_stamp' in customer and customer['result_stamp'] != result_identity(self.authoring, state):
            raise ReportAuthoringConflict(
                'The test results changed. Keep the earlier customer file and generate a new review copy.')

    def current_customer_path(self, state, customer):
        current = state.customer_outputs[-1]
        if (current['output_id'] != customer['output_id'] or not state.outputs
                or current.get('parent_output_id') != state.outputs[-1]['output_id']):
            raise ReportAuthoringConflict('Generate a customer report for the current Internal Report.')
        self._check_customer_results(state, current)
        artifact = customer['artifact']
        if customer.get('external_word'):
            source = ReportSource(**artifact)
            path = self.external_customer_output(state.project_id, source)
            if path is None or not path.is_file() or self.files.fingerprint(path) != source.sha256:
                raise ReportAuthoringConflict('The saved customer report is missing or changed. Generate and review it again.')
            return path
        target = self._ordinary_customer_snapshot(state)['items'][-1]
        path = Path(target['target'])
        if (not target['current'] or path.name != artifact['file_name']
                or target['old_sha256'] != artifact['sha256']):
            raise ReportAuthoringConflict('The saved customer report is missing or changed. Check the file in the project folder before generating it again.')
        return path

    def external_customer_output(self, project_id, artifact):
        """Resolve the reviewed ordinary output from its exact registered location."""
        state = self.authoring.repository.get(project_id)
        record = next((item for item in state.customer_outputs
                       if item['output_id'] == artifact.source_id and item.get('external_word')), None)
        if record is None:
            return None
        if record['artifact']['sha256'] != artifact.sha256 or record['artifact']['file_name'] != artifact.file_name:
            raise ReportAuthoringConflict('The customer report selection changed. Review the current report.')
        return self.authoring.live._location(state).path(artifact.file_name)

    def check_customer_destination(self, state, request, basis=None):
        self.authoring.live.require_write(state)
        snapshot = self._ordinary_customer_snapshot(state)
        selected = self._customer_destination(snapshot, basis)
        if state.live.get('internal'):
            history = self.authoring.repository.completed_deliveries(state.project_id)
            guard_issued_target(state, history, selected['file_name'])
            if not uses_report_content(state) and request.get('archive_previous') is False:
                raise ReportAuthoringConflict('Keep a recoverable copy before replacing the customer report.')
        confirm_target = (request.get('select_samples') or (basis is not None and request.get('customer_decisions') is not None)
                          or (state.live.get('internal') and selected['existing_sha256']))
        if (request.get('replace_customer_sha256') != selected['existing_sha256']
                or (confirm_target and request.get('customer_destination_token') != selected['token'])):
            raise ReportAuthoringConflict('The customer file changed or already exists. Review the destination and confirm again.')
        return snapshot

    def retain_customer(self, state, record, content, request, *, basis=None, revalidate=None):
        service = self.authoring
        snapshot = self.check_customer_destination(state, request, basis)
        target = snapshot['items'][-1]
        path = Path(target['target'])
        history_root = Path(target['history_root']) if request.get('archive_previous', True) else None
        record = {**record, 'artifact': {**record['artifact'], 'file_name': path.name},
                  'issues': ['Review customer content and pages before delivery.']}
        if uses_report_content(state):
            return self._publish_ordinary_customer(state, snapshot, record, content, request,
                                                   path, history_root, basis, revalidate)

        updated = replace(state, customer_outputs=(*state.customer_outputs, record))

        def publish():
            service.live.require_write(state)
            self.workspace.revalidate(state.project_id, snapshot)
            service.live.ensure_current(state)
            if request.get('select_samples') or state.live.get('internal'):
                if self.check_customer_destination(state, request) != snapshot:
                    raise ReportAuthoringConflict('The customer report destination changed. Review it again.')
            if history_root is None and is_internal_report(service.live.files.read(path)):
                raise ValueError('The same-name file is an internal report. Direct overwrite is unavailable.')
            service.live.files.publish(path, content, target['old_sha256'], history_root)
            service.live.ensure_current(state)
            if state.live.get('internal'):
                from .internal_output import verify_output
                verify_output(service.live, state)

        return service.repository.save_with_file(updated, request['expected_revision'], publish)

    def _customer_publication(self, state, request):
        operation = 'customer:' + digest(request)
        return operation, self.authoring.assets.worksheet_publication(state.project_id, operation)

    def replay_customer(self, state, request):
        if not state.customer_outputs or state.revision != request['expected_revision'] + 1:
            return None
        customer = state.customer_outputs[-1]
        if (customer.get('publication') or {}).get('id') != 'customer:' + digest(request):
            return None
        self.current_customer_path(state, customer)
        return state

    def recover_customer(self, state, request):
        service = self.authoring
        _, journal = self._customer_publication(state, request)
        proof = journal.read()
        if proof is None:
            return None
        output = proof['output']
        artifact = output['artifact']
        snapshot = self._ordinary_customer_snapshot(state)

        def verify():
            service.live.require_write(state)
            self._check_customer_results(state, output)
            current = self._ordinary_customer_snapshot(state)
            target = current['items'][-1]
            path = Path(target['target'])
            guard_issued_target(state, service.repository.completed_deliveries(state.project_id), path.name)
            if (current['authority_sha256'] != proof.get('authority_sha256')
                    or str(path) != proof['target'] or not journal.installed(path, proof)
                    or target['old_sha256'] != artifact['sha256'] or path.name != artifact['file_name']):
                raise ReportAuthoringConflict('Could not verify the interrupted customer report. Keep it for review.')

        updated = replace(state, customer_outputs=(*state.customer_outputs, output))
        with self.workspace.pin_customer_publication(state.project_id, snapshot):
            saved = service.repository.save_with_file(updated, request['expected_revision'], verify)
            journal.clear()
        return saved

    def _publish_ordinary_customer(self, state, snapshot, record, content, request,
                                   path, history_root, basis, revalidate):
        from .internal_output import _expire_overwrite_backups

        service = self.authoring
        operation, journal = self._customer_publication(state, request)
        target = snapshot['items'][-1]
        old_sha = target['old_sha256']
        recovery = history_root if history_root is not None else service.assets.generation_recovery(state.project_id, operation)
        record = {**record, 'publication': dict(id=operation, replaced=old_sha, created_at=service._now(),
                  existing_file_action='overwrite' if history_root is None else 'archive' if old_sha else None)}
        updated = replace(state, customer_outputs=(*state.customer_outputs, record))

        def publish(pin_backup):
            if self.check_customer_destination(state, request, basis) != snapshot:
                raise ReportAuthoringConflict('The customer report destination changed. Review it again.')
            revalidate()
            options = {}
            if old_sha:
                facts = service.live.files.archive_facts(path)
                if facts['sha256'] != old_sha or facts['identity'][:2] != target['old_identity']:
                    raise ReportAuthoringConflict('The reviewed customer file changed. Check it before replacing.')
                if is_internal_report(service.live.files.read(path)):
                    raise ReportAuthoringConflict('The same-name file is an internal report. Keep it and review the customer destination.')
                pin_backup(recovery)
                options.update(expected_target_identity=facts['identity'],
                               preserve_history_name=history_root is not None)
            service.live.files.publish(path, content, old_sha, recovery,
                on_staged=lambda stage: journal.stage(stage, dict(target=str(path), output=record,
                    authority_sha256=snapshot['authority_sha256'])), **options)

        with self.workspace.pin_customer_publication(state.project_id, snapshot) as pin_backup:
            try:
                saved = service.repository.save_with_file(updated, request['expected_revision'], lambda: publish(pin_backup))
            except (ValueError, OSError):
                journal.discard_uninstalled(path)
                if journal.read():
                    raise ReportAuthoringConflict('Customer Word was installed before the save completed. Retry the same reviewed request to verify it.')
                raise
            journal.clear()
        completed = (item['publication'] for item in state.customer_outputs if item.get('publication'))
        _expire_overwrite_backups(service.assets, state.project_id, completed)
        return saved

    def _facts_stamp(self, state, context):
        service = self.authoring
        return service._review_context_sha256(state, context, service._llcr_review_context(state, context),
                                              worksheet_stamp(service, state, context))

    @staticmethod
    def _content_stamp(facts, review):
        # Unused retained candidates do not revoke an otherwise unchanged content
        # review. Actual consumed sources are re-read separately before saving.
        return digest({'facts': facts,
            'regions': [{'id': item['region_id'], 'sha256': item['sha256'], 'status': item['status'],
                         'reasons': item['reasons']} for item in review['regions']],
            'findings': review['findings'], 'numbering': review['numbering']})

    @staticmethod
    def _incomplete_content(review):
        # Only explicit initialization markers, not historical uses of "draft"
        # or speculative business rules about signatures and blank table cells.
        markers = ('Conclusions will be completed after testing and review',
                   '[To be assigned]', '[To be confirmed]', '[RECEIVED SAMPLES DATE]',
                   '[PRODUCT NAME]', '[TEST DESCRIPTION]', '[GS-XX-XXXX (Rev.X, DATE)]', 'DDMMMYYYY')
        issues = []
        for region in review['regions']:
            text = ' '.join(region['text'].casefold().split())
            for marker in (*markers, *sorted(unfilled_variables(region['text']))):
                if ' '.join(marker.casefold().split()) in text:
                    issues.append({'code': 'content_incomplete', 'location': region['region_id'],
                        'message': f"Replace the unfilled report placeholder '{marker}' in {region['kind']} ({region['region_id']}) before delivery. Retained-content confirmation cannot waive it."})
        return issues

    @staticmethod
    def _visual(output, document_sha256=None):
        preview = output.get('visual_preview') or {}
        return (preview.get('output_sha256') == output['artifact']['sha256']
            and (document_sha256 is None or
                 preview.get('document_sha256', output['artifact']['sha256']) == document_sha256)
            and preview.get('status') == 'visually_reviewed'
            and preview.get('reviewed_pages') == list(range(1, preview.get('page_count', 0) + 1))
            and preview.get('page_count', 0) > 0)

    def _word_scope_issues(self, project_id, output, customer, coverage, scope):
        issues = []
        for role, copy in [('Internal', output), ('Customer', customer)]:
            if copy is None:
                continue
            artifact = ReportSource(**copy['artifact'])
            key = (artifact.sha256, scope['scope_id'])
            try:
                if key not in self._interim_checks:
                    path = self.authoring.assets.path(project_id, artifact)
                    self._interim_checks[key] = interim_word_issues(path, coverage['rows'], scope)
                messages = self._interim_checks[key]
            except (OSError, KeyError, ValueError, BadZipFile, XMLSyntaxError, OfficeProtectedDocumentError):
                messages = ['The Interim conclusions and result tables could not be read.']
            issues.extend({'code': 'interim_word_scope', 'message': f'{role} Word: {message}'} for message in messages)
        return issues

    def status(self, project_id):
        state, _ = self.authoring.state(project_id)
        if not state.outputs or (state.live or {}).get('preparing'):
            return {'can_save': False, 'issues': [{'code': 'working_copy_missing', 'message': 'Create or select the project report first.'}],
                'operation': None, 'preview_sha256': None}
        output = state.outputs[-1]
        customer = next((item for item in reversed(state.customer_outputs) if item['parent_output_id'] == output['output_id']), None)
        return self.preview(project_id, {'expected_revision': state.revision, 'output_id': output['output_id'],
            'output_sha256': output['artifact']['sha256'], 'customer_output_id': customer['output_id'] if customer else None})

    def preview(self, project_id, request, *, prepare_interim=True):
        service = self.authoring
        state, context = service._editable(project_id, request['expected_revision'])
        if (state.live or {}).get('preparing'):
            raise ReportAuthoringConflict('Create the project report before reviewing delivery.')
        output = service._current_output(state, request['output_id'])
        if output['artifact']['sha256'] != request['output_sha256']:
            raise ReportAuthoringConflict('The project report changed. Review this version again.')
        issues = []
        def issue(code, message):
            issues.append({'code': code, 'message': message})
        reviewed = last_sync(state)
        information = None
        if service.read_information:
            information = service.read_information(project_id, context)
            if not information.basic_confirmed:
                issue('basic_information_pending', 'Confirm Basic Information before delivery.')
            if reviewed and reviewed['signature'] != information.signature:
                issue('project_information_changed', 'Use Update project information to review the current project and Matrix before delivery.')
        report_content = service.assets.read(project_id, ReportSource(**output['artifact']))
        fingerprint = self._facts_stamp(state, context)
        coverage = service.coverage(project_id)
        selection = request.get('delivery_scope')
        scope, blockers, outside = resolve_delivery_scope(coverage, selection)
        issues.extend(blockers)
        if selection and not selection.get('conclusions_checked'):
            issue('scope_review_required', 'Check that the conclusions of both reviewed Word files match the selected Interim scope.')
        path = service.assets.path(project_id, ReportSource(**output['artifact']))
        chapters = WordChapters().inspect(path, header_reader=WordHeaders())
        customer_copy = None
        chapter_two = next((c for c in chapters if c['number'] == 2), {})
        conclusion = conclusion_status(service, state, context, output, chapter_two, coverage=coverage, info=information)
        review = service.document_review.inspect(project_id, output['output_id'], state.revision,
                                                 coverage=coverage, conclusion=conclusion)
        incomplete = self._incomplete_content(review)
        issues.extend(incomplete)
        if conclusion.get('conflict'):
            issue('conclusion_conflict', conclusion['conflict'])
        if chapter_two and conclusion['status'] == 'unreviewed':
            issue('conclusion_scope_changed', 'Confirm Chapter 2 against the evidence for the selected steps.')
        if conclusion['status'] != 'unreviewed' and (conclusion['status'] != 'current'
                or {step_key(step) for step in conclusion['scope']} != {step_key(step) for step in scope['steps']}):
            issue('conclusion_scope_changed', 'Review Chapter 2 against the evidence and steps selected for this delivery.')
        revision_id = request.get('_revision_id')
        saved_scopes = []
        if revision_id is None:
            prior = self.receipts.records(project_id) if self.receipts else []
            saved_scopes = [self._public_receipt(record) for record in prior]
            saved_scopes.extend(service.repository.completed_deliveries(project_id))
            revisions = [int(entry['revision_id'][1:]) for entry in saved_scopes
                if (entry.get('scope') or {}).get('scope_id') == scope['scope_id'] and entry.get('revision_id')]
            revision_id = f'R{max(revisions, default=0) + 1:04d}'
        if review['findings'] or not review['numbering']['ready']:
            issue('content_conflict', 'Resolve the reported content, photo or figure-reference conflicts.')
        if review['base_role'] == 'layout_reference':
            if not review['complete']:
                issue('inherited_content', 'Check inherited content against the project evidence before delivery.')
        elif not incomplete and output.get('content_review', {}).get('content_sha256') != self._content_stamp(fingerprint, review):
            issue('content_review_required', 'Review the retained content of this exact project report.')
        actual_internal_sha = sha256(report_content).hexdigest() if (state.live or {}).get('document_content') else None
        if not self._visual(output, actual_internal_sha):
            issue('internal_visual_required', 'Inspect every page of this exact Internal Report Word preview.')
        elif output.get('visual_preview'):
            service.assets.read(project_id, ReportSource(**output['visual_preview']['artifact']))
        selected = request.get('customer_output_id')
        customer = next((item for item in state.customer_outputs if item['output_id'] == selected), None) if selected else None
        matching_customer = customer and customer['parent_output_id'] == output['output_id']
        if selected and not matching_customer:
            issue('customer_parent_changed', 'Use a customer report generated from this Internal Report version.')
        if (customer and getattr(state, 'live', None) and not selection
                and state.customer_outputs[-1]['output_id'] != selected):
            issue('customer_superseded', 'Review the latest generated customer report before final delivery.')
        if not customer:
            issue('customer_copy_required', 'Generate and review the matching customer report.')
        else:
            customer_source = ReportSource(**customer['artifact'])
            service.assets.read(project_id, customer_source)
            customer_path = service.assets.path(project_id, customer_source)
            if matching_customer:
                customer_copy = ReleaseCopy(customer_source.file_name if state.live else '',
                                            WordChapters().inspect(customer_path, header_reader=WordHeaders()))
            for region in service.document_review.inspector.inspect(customer_path)['regions']:
                fields = unfilled_variables(region['text'])
                if fields:
                    issue('content_incomplete', f"Customer Word ({region['region_id']}): complete "
                          + ', '.join(sorted(fields)) + ' before delivery.')
            audit = customer.get('audit') or {}
            if not audit.get('passed') or audit.get('output_sha256') != customer['artifact']['sha256'] or audit.get('review_context_sha256') != fingerprint:
                issue('customer_disclosure_required', 'Run the current customer content and confidentiality check; unresolved items cannot be waived here.')
            if not self._visual(customer):
                issue('customer_visual_required', 'Inspect every page of this exact customer Word preview.')
            else:
                service.assets.read(project_id, ReportSource(**customer['visual_preview']['artifact']))
        structured = bool(reviewed.get('template') or any(c['number'] in (4, 5) for c in chapters))
        registered = (state.live or {}).get('dl_number') or (information.report.report_number if information else '')
        generation = (state.live or {}).get('generation') or {}
        internal = ReleaseCopy(generation.get('file_name') or (state.live or {}).get('relative_path') or '', chapters)
        differences = release_differences(internal, customer_copy, registered, scope['kind'] == 'interim', structured)
        comparison = consistency.compare(state, output, path, information, scope, chapters, release_items=differences)
        if any(i['blocking'] or not i['reason'] for i in comparison['items']):
            issue('report_consistency', 'Resolve report differences or explain equivalent wording before delivery.')
        if selection:
            issues.extend(self._word_scope_issues(project_id, output, customer, coverage, scope))
        used_sources = {item.source_id for item in state.mappings}
        ancestors = list(service.document_review._ancestors(state, output))
        used_sources.update(photo_dependencies(ancestors))
        decisions, _ = _region_history(ancestors)
        for region in review['regions']:
            # Keep unavailable evidence blocking until this region is checked again.
            current = (region.get('decision') or decisions.get(region['region_id'])
                       or decisions.get(region['group_id']))
            if current:
                used_sources.add(current['source_id'])
        layout_origin = migrated_layout_origin(state)
        for ancestor in ancestors:
            if ancestor['operation'] == 'prepare_base' and state.base_source_id != layout_origin:
                origin = ancestor.get('evidence', {}).get('project_information', {})
                if origin.get('mode') == 'similar':
                    # A selected layout is frozen. A later namesake only supersedes
                    # evidence, which still goes through the current-version check.
                    try:
                        service.assets.read(project_id, service._source(state, state.base_source_id))
                    except (LookupError, ValueError, OSError):
                        issue('source_unavailable', 'The retained historical layout is unavailable.')
                else:
                    used_sources.add(state.base_source_id)
        # Legacy reports have no text-only replacements. Check retained customer
        # regions in addition to active decisions whenever such a save exists.
        replaced = any(o.get('evidence', {}).get('worksheet_body') for o in state.outputs)
        ids = (service.active_result_ids(state, include_retained_regions=True) if replaced
               else service.active_result_ids(state))
        for result_id in ids:
            try:
                # Delivery coverage checked the selected steps. This pass also
                # checks source availability outside the selected Interim scope.
                result = service._retained_result(state, context, result_id, include_peers=False)
                used_sources.add(result['source_id'])
            except (LookupError, ValueError, OSError):
                issue('source_unavailable', 'An applied result no longer has readable current evidence.')
        for source_id in used_sources - {None}:
            source = service._source(state, source_id)
            if not service.document_review._source_current(state, source_id, source.sha256):
                issue('source_unavailable', 'A report dependency is missing or superseded. Review its current source.')
        workspace = None
        if self.workspace is None:
            issue('workspace_unavailable', 'Set up the project folder before delivery.')
        else:
            try:
                live = getattr(state, 'live', None)
                if live is not None and not live.get('relative_path'):
                    issue('report_unbound', 'Connect the current project report before delivery.')
                elif selection:
                    if live and live.get('internal'):
                        self._customer_snapshot(state)
                    source_names = None if request.get('_revision_id') else {
                        'internal': output['artifact']['file_name'],
                        'customer': customer['artifact']['file_name'] if customer else '',
                    }
                    workspace = self.workspace.interim_snapshot(project_id, scope['scope_id'], revision_id,
                                                               source_names=source_names, prior=saved_scopes)
                elif live:
                    workspace = self._customer_snapshot(state)
                    internal_sha = generation.get('sha256') if live.get('internal') else output['artifact']['sha256']
                    if actual_internal_sha and actual_internal_sha != internal_sha:
                        issue('generated_layout_changed',
                              'The approved template or report layout changed. Generate and review the current report again.')
                    for item, version in zip(workspace['items'], (output, customer)):
                        renamed = (version and item['role'] == 'customer'
                                   and Path(item['target']).name != version['artifact']['file_name'])
                        expected_sha = internal_sha if item['role'] == 'internal' else (
                            version['artifact']['sha256'] if version else None)
                        if version and (renamed or item['old_sha256'] != expected_sha):
                            issue('project_report_changed', f"The {item['role']} report is missing or changed. "
                                  'Check the project files and review the latest reports.')
                else:
                    workspace = self.workspace.snapshot(project_id)
            except OSError:
                logger.exception('Report delivery destination cannot be read for project %s', project_id)
                issue('workspace_unavailable', 'The project report folder cannot be read. Check folder access and inspect again.')
            except (ValueError, LookupError) as exc:
                issue('workspace_unavailable', str(exc))
        # Display labels duplicate existing evidence. Keep old save receipts replayable.
        basis = {**coverage, 'rows': [{k:v for k,v in row.items() if k != 'evidence'} for row in coverage['rows']]}
        context_hash = digest({'review': self._content_stamp(fingerprint, review), 'coverage': basis,
            'internal': output['artifact']['sha256'], 'internal_visual': output.get('visual_preview'),
            'customer': customer, 'context': context})
        if (state.live or {}).get('internal'):
            context_hash = digest([context_hash, generation.get('id')])
        if comparison['items']:
            context_hash = digest([context_hash, comparison])
        if selection:
            context_hash = digest({'basis': context_hash, 'scope': scope, 'checked': selection['conclusions_checked']})
        preview_hash = digest({'context': context_hash, 'workspace': workspace, 'revision_id': revision_id})
        active = self.receipts.active(project_id) if self.receipts else None
        operation = self._public_receipt(active) if active else self.public_projection(state.delivery)
        pending_projection = state.delivery and state.delivery.get('status') != 'completed'
        if state.live is not None:
            release = service.live.release(state, recovering=bool(pending_projection))
            if release['protected']:
                issue('report_protected', release['protection_reason'])
        operation_matches = bool(operation and operation.get('output_id') == output['output_id']
            and operation.get('customer_output_id') == selected and operation.get('basis_sha256') == context_hash)
        if operation_matches and operation.get('status') == 'completed':
            try:
                prior = self.receipts.read(project_id, operation['operation_id'])
                for item in prior['items']:
                    self.receipts.item(project_id, prior['operation_id'], item['role']).verify_saved(self.files)
            except (LookupError, ValueError, OSError, RuntimeError):
                operation_matches = False
        interim_preview = None
        live = getattr(service, 'live', None)
        if prepare_interim and selection and live and live.content_migration_required(state):
            issue('report_content_migration_required', 'Migrate the saved report before preparing Interim output.')
        elif prepare_interim and selection and workspace and matching_customer and not active and not pending_projection:
            # A layout-only download has no delivery basis. Save still recomputes all checks
            # and requires an Interim manifest with the matching delivery basis.
            delivery_basis = preview_hash if not issues else None
            try:
                interim_preview = prepare_interim_preview(service, state, output, customer, workspace,
                                                          scope['scope_id'], delivery_basis, saved_scopes)
            except (ValueError, OSError, RuntimeError, BadZipFile, XMLSyntaxError) as exc:
                logger.warning('Could not prepare the Interim preview for project %s', project_id, exc_info=True)
                issue('interim_preview_unavailable', f'Could not prepare the marked Interim reports. {exc}')
            else:
                preview_hash = interim_preview
        can_save = not issues and not active and not pending_projection
        public_workspace = self._public_workspace(workspace, show_destinations=can_save)
        if interim_preview:
            preview_path = (f"/api/projects/{quote(project_id, safe='')}/report-workspace/authoring"
                            f"/live/interim-preview/{interim_preview}")
            for item in public_workspace['files']:
                item['preview_download_url'] = f"{preview_path}/{item['role']}?expected_revision={state.revision}"
        # A possible missing type is not evidence of actual use or a difference requiring sign-off.
        if scope['matrix_id']:
            excluded = {step_key(row) for row in coverage['rows'] if row['status'] == 'not_applicable'}
            advice = equipment_advisory(chapters, (s for s in scope['steps'] if step_key(s) not in excluded))
            if advice:
                comparison['notices'].append(advice)
        return {'can_save': can_save, 'issues': issues, 'consistency': comparison, 'output_id': output['output_id'],
            'output_sha256': output['artifact']['sha256'], 'customer_output_id': selected,
            'preview_sha256': preview_hash, 'review_sha256': review['review_sha256'],
            'context_sha256': context_hash, 'workspace': public_workspace,
            'operation': operation, 'operation_matches_current': operation_matches,
            'scope': scope, 'revision_id': revision_id, 'outside_pending': outside,
            'expected_revision': state.revision, '_workspace': workspace, '_review_facts': fingerprint}

    def interim_preview_file(self, project_id, expected_revision, role, preview_sha256):
        service = self.authoring
        service._editable(project_id, expected_revision)
        artifacts = retained_interim_preview(service.assets, project_id, expected_revision, preview_sha256)
        artifact = artifacts[role]
        return artifact.file_name, service.assets.read(project_id, artifact)

    @staticmethod
    def public_projection(projection):
        return {key: value for key, value in projection.items() if key != 'approved_intent'} if projection else None

    @staticmethod
    def _public_workspace(snapshot, *, show_destinations):
        if snapshot is None:
            return None
        return {'files': [{'role': item['role'], 'file_name': Path(item['target']).name,
            **({'destination': item['target']} if show_destinations else {}),
            'replaces_existing': bool(item['current']) and not snapshot.get('live', False),
            'archive_required': bool(item['current']) and not snapshot.get('live', False)}
            for item in snapshot['items']], 'notice': ('Saves a separate marked Interim pair for the reviewed scope.'
                if snapshot.get('interim_folder') else
                'Records the reviewed files without changing them. Submit for approval separately.'
                if snapshot.get('live') else 'Existing reports are retained in History/Report. This is not formal release.')}

    @staticmethod
    def _public_receipt(record):
        request = record['context']['request'] if 'request' in record['context'] else {}
        return {'operation_id': record['operation_id'], 'status': record['status'],
            'output_id': request.get('output_id'), 'output_sha256': request.get('output_sha256'),
            'customer_output_id': request.get('customer_output_id'),
            'customer_sha256': next((item['sha256'] for item in record['items'] if item['role'] == 'customer'), None),
            'basis_sha256': record['context'].get('context_sha256'), 'scope': record['context'].get('scope'),
            'revision_id': record['context'].get('revision_id'), 'saved_at': record['context'].get('confirmed_at'),
            **({'interim_number': record['context']['workspace']['interim_number']}
               if record['context'].get('workspace', {}).get('interim_number') else {}),
            'items': [{'role': item['role'], 'file_name': Path(item['target']).name, 'sha256': item['sha256'], 'status': item['status']} for item in record['items']],
            **{key: record['context'][key] for key in ('reviewed_internal_asset', 'reviewed_customer_asset')
               if key in record['context']}}

    def _history_entries(self, project_id):
        state, _ = self.authoring.state(project_id)
        receipts = {r['operation_id']: r for r in self.receipts.records(project_id)} if self.receipts else {}
        entries = {}
        for projection in self.authoring.repository.completed_deliveries(project_id):
            operation = projection.get('operation_id')
            # Older formal locks may lack a downloadable pair. Never manufacture one.
            if not operation or not projection.get('items') or entries.get(operation, {}).get('formal_release') is True:
                continue
            entry = self.public_projection(projection)
            entry['items'] = [{**item, 'sha256': item.get('sha256') or entry.get(
                'output_sha256' if item['role'] == 'internal' else 'customer_sha256')} for item in projection['items']]
            entries[entry['operation_id']] = entry
        for operation, record in receipts.items():
            if entries.get(operation, {}).get('formal_release') is True:
                # A file journal proves installation, not authorization to discard signing metadata.
                continue
            if record['status'] == 'completed':
                # An interrupted SQLite commit can leave a verification receipt without a delivery.
                if record['context'].get('verify_only') and operation not in entries:
                    continue
                entry = self._public_receipt(record)
                for key in ('saved_at', 'generation_id', 'reviewed_internal_asset', 'reviewed_customer_asset'):
                    if entries.get(operation, {}).get(key):
                        entry[key] = entries[operation][key]
                entry['formal_release'] = False
                entries[operation] = entry
            else:
                entries.pop(operation, None)
        return state, {key: item for key, item in entries.items()
                if {f['role'] for f in item['items']} == {'internal', 'customer'}}, receipts

    def _history_inventory(self, project_id):
        try:
            return self.workspace.portable_inventory(project_id)
        except (LookupError, OSError, ValueError, RuntimeError):
            return {}

    def _issued_path(self, state, entry, role, receipt, inventory=None):
        # Immutable reviewed assets follow the exact delivery output, even if the
        # formal Word's filename was reused for a later revision.
        project_id = state.project_id
        issued = next(item for item in entry['items'] if item['role'] == role)
        reviewed = entry.get(f'reviewed_{role}_asset')
        if reviewed:
            artifact = ReportSource(**reviewed)
            if artifact.sha256 != issued['sha256'] or artifact.role != 'delivery_evidence':
                raise ReportAuthoringConflict('The reviewed report no longer matches the delivery receipt.')
            try:
                self.authoring.assets.read(project_id, artifact)
            except (ValueError, OSError) as exc:
                raise ReportAuthoringConflict('The verified delivery copy is unavailable or changed.') from exc
            return self.authoring.assets.path(project_id, artifact), issued['file_name']
        archive = None
        if getattr(state, 'live', None) is not None:
            output_id = entry.get('output_id' if role == 'internal' else 'customer_output_id')
            outputs = state.outputs if role == 'internal' else state.customer_outputs
            output = next((item for item in outputs if item['output_id'] == output_id), None)
            if output is None and (entry.get('scope') or {}).get('kind', 'final') == 'final':
                for record in (state.live or {}).get('archived_revisions', ()):
                    output = next((item for item in record['outputs'] if item['output_id'] == output_id), None)
                    if output is not None:
                        archive = record
                        break
            if output and output['artifact']['sha256'] == issued['sha256']:
                artifact = ReportSource(**output['artifact'])
                try:
                    self.authoring.assets.read(project_id, artifact)
                except (ValueError, OSError):
                    logger.warning('Retained report asset %s is unavailable or changed', output_id, exc_info=True)
                else:
                    return self.authoring.assets.path(project_id, artifact), issued['file_name']
            elif archive:
                raise ReportAuthoringConflict('The archived output no longer matches the delivery record.')
            if state.live.get('internal') and entry.get('formal_release') is True:
                raise ReportAuthoringConflict('The retained issued file is unavailable or changed. Check the issue archive.')
        if self.workspace is None:
            raise ReportAuthoringConflict('The project folder is not registered.')
        if receipt:
            original = next(item for item in receipt['items'] if item['role'] == role)
            path = self.workspace.issued_file(project_id, receipt, original)
        else:
            if inventory is None:
                inventory = self._history_inventory(project_id)
            if archive:
                # A portable inventory proves bytes at a location, not which revision
                # created a reused filename. Limit lookup to the recorded archive.
                names = {f"History/Report/{item['archive_name']}" for item in archive['files']
                         if item['file_name'] == output['artifact']['file_name']}
                inventory = {name: value for name, value in inventory.items() if name in names}
            if not inventory:
                raise ReportAuthoringConflict('The local delivery journal and a verified portable inventory are unavailable.')
            path = self.workspace.restored_file(project_id, entry, issued, inventory)
        return path, issued['file_name'] if archive else path.name

    def history(self, project_id):
        state, entries, receipts = self._history_entries(project_id)
        inventory = (self._history_inventory(project_id)
                     if self.workspace and any(key not in receipts for key in entries) else {})
        for key, entry in entries.items():
            for item in entry['items']:
                try:
                    _, name = self._issued_path(state, entry, item['role'], receipts.get(key), inventory)
                    item.update(file_name=name, download_url=
                        f"/api/projects/{quote(project_id, safe='')}/report-workspace/authoring/delivery/history/{key}/{item['role']}")
                except (LookupError, OSError, ValueError, RuntimeError):
                    item['status'] = 'missing_or_changed'
            entry['status'] = 'completed' if all(item.get('download_url') for item in entry['items']) else 'needs_review'
        return sorted(entries.values(), key=lambda entry: (entry.get('saved_at') or '', entry['operation_id']), reverse=True)

    def history_file(self, project_id, operation_id, role):
        state, entries, receipts = self._history_entries(project_id)
        if operation_id not in entries:
            raise LookupError('This reviewed report pair has not finished saving.')
        entry = entries[operation_id]
        item = next(item for item in entry['items'] if item['role'] == role)
        path, _ = self._issued_path(state, entry, role, receipts.get(operation_id))
        data = path.read_bytes()
        if sha256(data).hexdigest() != item['sha256']:
            raise ReportAuthoringConflict('The saved Word file changed while being read.')
        return item['file_name'], data

    def confirm_content(self, project_id, request):
        service = self.authoring
        state, context, output, review = service.document_review.current(project_id, request)
        if output in state.customer_outputs:
            raise ValueError('Review retained content on the Internal Report, not its customer copy.')
        if review['base_role'] != 'original' or request['review_sha256'] != review['review_sha256']:
            raise ReportAuthoringConflict('Only the current project original can use this retained-content confirmation. Review its exact version.')
        incomplete = self._incomplete_content(review)
        if incomplete:
            raise ValueError(' '.join(item['message'] for item in incomplete))
        if review['findings'] or not review['numbering']['ready']:
            raise ValueError('Resolve detected content conflicts before recording retained-content review.')
        record = {'review_sha256': review['review_sha256'], 'confirmed_by': request['confirmed_by'],
            'confirmed_at': service._now(), 'notes': request['notes'],
            'content_sha256': self._content_stamp(self._facts_stamp(state, context), review)}
        return service.document_review._save_output(state, output, content_review=record)

    def _record_live(self, state, record, reviewed_facts):
        service = self.authoring
        approved = record['context']
        projection = self._public_receipt(record)
        for item in projection['items']:
            item['status'] = 'unchanged'
        projection.update(status='completed', intent_sha256=record['intent_sha256'],
                          confirmed_by=approved['confirmed_by'], formal_release=False,
                          preview_sha256=approved['preview_sha256'])
        if state.live.get('internal'):
            projection['generation_id'] = state.live['generation']['id']

        def verify():
            service.live.require_write(state)
            # Signatures can change without a new Word revision. Check them under
            # the database write reservation before recording a delivery receipt.
            if self._facts_stamp(state, service.project_context(state.project_id)) != reviewed_facts:
                raise ReportAuthoringConflict('Report evidence changed during review. Check the latest results again.')
            current = self._customer_snapshot(state)
            if current != approved['workspace']:
                raise ReportAuthoringConflict('The project files changed during review. Check the current reports again.')
            for target in record['items']:
                reviewed = approved.get(f"reviewed_{target['role']}_asset")
                if not reviewed:
                    continue
                artifact = ReportSource(**reviewed)
                data = service.live.files.read(Path(target['target']))
                if len(data) != artifact.size_bytes or sha256(data).hexdigest() != artifact.sha256:
                    raise ReportAuthoringConflict('The generated report changed during delivery review.')
                service.assets.retain(state.project_id, artifact, data)
            self.receipts.record_existing(record, self.files)

        return service.repository.save_with_file(replace(state, delivery=projection), state.revision, verify)

    def save(self, project_id, request):
        service = self.authoring
        operation_id = request.get('operation_id')
        if not operation_id:
            previous, _ = service.state(project_id)
            saved = previous.delivery or {}
            if saved.get('preview_sha256') == request.get('preview_sha256') or previous.revision != request.get('expected_revision'):
                for existing in self.receipts.records(project_id):
                    original = existing['context']
                    if (existing['status'] == 'completed' and original.get('preview_sha256') == request.get('preview_sha256')
                            and all(original['request'].get(key) == request.get(key) for key in
                                    ('output_id', 'output_sha256', 'customer_output_id', 'delivery_scope'))):
                        return self.save(project_id, {'operation_id': existing['operation_id']})
        if operation_id:
            state, _ = service.state(project_id)
            try:
                record = self.receipts.read(project_id, operation_id)
            except LookupError:
                stored = (state.delivery or {}).get('approved_intent')
                if not stored or stored['operation_id'] != operation_id:
                    raise ReportAuthoringConflict('The approved report save intent is unavailable.')
                approved = stored['context']
                check = self.preview(project_id, {**approved['request'], 'expected_revision': state.revision},
                                     prepare_interim=False)
                if check['issues'] or check['context_sha256'] != approved['context_sha256']:
                    raise ReportAuthoringConflict('Report checks changed before the save began. Retain the pending intent for recovery review.')
                self.workspace.revalidate(project_id, approved['workspace'])
                record = self.receipts.begin(project_id, operation_id, stored['context'], stored['items'])
            if record['status'] == 'completed':
                if (record['context'].get('verify_only')
                        and (state.delivery or {}).get('operation_id') != operation_id):
                    raise ReportAuthoringConflict('This review is no longer current. Check the latest project reports.')
                for item in record['items']:
                    self.workspace.issued_file(project_id, record, item)
                return state
            if not state.delivery or state.delivery.get('intent_sha256') != record['intent_sha256']:
                raise ReportAuthoringConflict('The original save intent cannot be proven. Retain files for review.')
            approved = record['context']
            identity = {**approved['request'], 'expected_revision': state.revision}
            current = self.preview(project_id, identity, prepare_interim=False)
            if current['issues'] or current['context_sha256'] != approved['context_sha256']:
                raise ReportAuthoringConflict('Report evidence changed during an unfinished save. Retain saved files and review recovery.')
            self.workspace.revalidate(project_id, approved['workspace'])
        else:
            current = self.preview(project_id, request, prepare_interim=False)
            selection = request.get('delivery_scope')
            if (not current['can_save']
                    or (not selection and request['preview_sha256'] != current['preview_sha256'])):
                raise ReportAuthoringConflict('The reports or delivery checks changed. Review the latest delivery details.')
            state, _ = service._editable(project_id, request['expected_revision'])
            if getattr(state, 'live', None) is not None:
                service.live.require_write(state)
            operation_id = uuid4().hex
            customer = next(item for item in state.customer_outputs if item['output_id'] == request['customer_output_id'])
            artifacts = (retained_interim_preview(service.assets, project_id, state.revision, request['preview_sha256'],
                                                   basis_sha256=current['preview_sha256']) if selection else
                         {'internal': ReportSource(**state.outputs[-1]['artifact']),
                          'customer': ReportSource(**customer['artifact'])})
            reviewed_assets = {}
            interim_evidence = []
            if selection and (state.live or {}).get('document_content'):
                for role, draft in artifacts.items():
                    data = service.assets.read(project_id, draft)
                    artifact = replace(draft, source_id=uuid4().hex, role='delivery_evidence',
                                       created_at=service._now())
                    interim_evidence.append((artifact, data))
                    artifacts[role] = artifact
                    reviewed_assets[f'reviewed_{role}_asset'] = asdict(artifact)
            if not selection and (state.live or {}).get('document_content'):
                from .internal_output import verify_output
                path = verify_output(service.live, state)
                data = service.live.files.read(path)
                published_sha = state.live['generation']['sha256']
                if sha256(data).hexdigest() != published_sha:
                    raise ReportAuthoringConflict('The generated report changed. Review the current project file.')
                artifacts['internal'] = ReportSource(uuid4().hex, 'delivery_evidence', path.name, published_sha,
                                                     len(data), service._now())
                reviewed_assets['reviewed_internal_asset'] = asdict(artifacts['internal'])
                if customer.get('external_word'):
                    path = self.current_customer_path(state, customer)
                    data = service.live.files.read(path)
                    expected = customer['artifact']['sha256']
                    if sha256(data).hexdigest() != expected:
                        raise ReportAuthoringConflict('The customer report changed. Review the current project file.')
                    artifacts['customer'] = ReportSource(uuid4().hex, 'delivery_evidence', path.name, expected,
                                                         len(data), service._now())
                    reviewed_assets['reviewed_customer_asset'] = asdict(artifacts['customer'])
            items = []
            for target in current['_workspace']['items']:
                artifact = artifacts[target['role']]
                if selection and artifact.file_name != Path(target['target']).name:
                    raise ReportAuthoringConflict('The Interim report destination changed. Review the latest delivery details.')
                items.append({**target, 'source': str(service.assets.path(project_id, artifact)), 'sha256': artifact.sha256})
            approved = {'request': {key: request[key] for key in ('output_id', 'output_sha256', 'customer_output_id')},
                'context_sha256': current['context_sha256'], 'workspace': current['_workspace'],
                'confirmed_by': request['confirmed_by'], 'preview_sha256': request['preview_sha256']}
            approved.update(scope=current['scope'], revision_id=current['revision_id'], confirmed_at=service._now())
            approved.update(reviewed_assets)
            if current['consistency']['items']:
                approved['consistency'] = current['consistency']
            approved['request']['_revision_id'] = current['revision_id']
            if request.get('delivery_scope'):
                approved['request']['delivery_scope'] = request['delivery_scope']
                if Path(current['_workspace']['interim_folder']).exists():
                    raise ReportAuthoringConflict('This Interim revision directory already exists. Inspect it before saving.')
            if current['_workspace'].get('live'):
                approved['verify_only'] = True
                prepared = self.receipts.prepare(project_id, operation_id, approved, items)
                return self._record_live(state, prepared, current['_review_facts'])
            record = self.receipts.prepare(project_id, operation_id, approved, items)
            pending = replace(state, delivery={**self._public_receipt(record),
                'intent_sha256': record['intent_sha256'], 'approved_intent': record})
            if interim_evidence:
                def retain_approved_pair():
                    self.workspace.revalidate(project_id, approved['workspace'])
                    if Path(approved['workspace']['interim_folder']).exists():
                        raise ReportAuthoringConflict(
                            'The Interim revision directory appeared during review. Inspect it before saving.')
                    for artifact, content in interim_evidence:
                        service.assets.retain(project_id, artifact, content)

                state = service.repository.save_with_file(pending, state.revision, retain_approved_pair)
            else:
                state = service.repository.save_durable(pending, state.revision)
            record = self.receipts.begin(project_id, operation_id, approved, items)
        if approved.get('scope', {}).get('kind') == 'interim':
            self.workspace.open_interim_folder(project_id, approved['scope'], approved['revision_id'], approved['workspace'])
        for item in record['items']:
            def validate():
                self.workspace.revalidate(project_id, approved['workspace'])
                now, _ = service.state(project_id)
                check = self.preview(project_id, {**approved['request'], 'expected_revision': now.revision},
                                     prepare_interim=False)
                if check['issues'] or check['context_sha256'] != approved['context_sha256']:
                    raise ReportAuthoringConflict('Report evidence changed while saving. Resume only after recovery review.')
            def persist(result):
                nonlocal state
                validate()
                now, _ = service.state(project_id)
                projected = {**(now.delivery or {}), 'status': 'saving', 'last_saved_role': item['role'],
                    'saved_sha256': result.current_sha256}
                state = service.repository.save_durable(replace(now, delivery=projected), now.revision)
            try:
                self.files.publish_regenerated_current(source_path=Path(item['source']), expected_source_sha256=item['sha256'],
                    current_path=Path(item['current']) if item['current'] else None, expected_current_sha256=item['old_sha256'],
                    target_path=Path(item['target']), history_root=Path(item['history_root']), persist=persist,
                    pre_publish=validate, receipt=self.receipts.item(project_id, operation_id, item['role']))
            except (OSError, RuntimeError, ValueError) as exc:
                logger.exception('Report delivery %s stopped at %s for project %s', operation_id, item['role'], project_id)
                raise ReportAuthoringConflict(f"{item['role'].title()} report save is unfinished. Close any open Word file, check storage access, then resume this operation. If recovery reports a changed identity, retain all files for review.") from exc
        record = self.receipts.read(project_id, operation_id)
        for item in record['items']:
            self.receipts.item(project_id, operation_id, item['role']).verify_saved(self.files)
        now, _ = service.state(project_id)
        final = service.repository.save_durable(replace(now, delivery={**self._public_receipt(record), 'status': 'completed',
            'intent_sha256': record['intent_sha256'], 'confirmed_by': approved['confirmed_by'],
            'saved_at': service._now(), 'formal_release': False, 'preview_sha256': approved['preview_sha256']}), now.revision)
        for item in record['items']:
            self.receipts.item(project_id, operation_id, item['role']).verify_saved(self.files)
        self.receipts.complete(project_id, operation_id)
        return final
