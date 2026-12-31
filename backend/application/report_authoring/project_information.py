"""Build and reconcile working reports against a reviewed project snapshot."""
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from backend.application.test_report_draft_service import TestReportDraftData
from backend.application.project_schedule_output import ConfirmedProjectScheduleSnapshot
from backend.domain.local_identity import DEFAULT_LAB_TEST_TITLE
from .purpose_wording import SUGGESTED_PURPOSE, UNRESOLVED_PURPOSE, generated_purpose, purpose_specification
from backend.domain.report_authoring import ReportAuthoringConflict, ReportAuthoringState, ReportSource
from backend.infrastructure.files.report_authoring_assets import REFERENCE_REVIEW_PREFIX


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


@dataclass(frozen=True)
class ProjectInformation:
    report: TestReportDraftData
    basic_confirmed: bool
    template: Path | None
    template_error: str | None
    warnings: tuple[str, ...]
    schedule: ConfirmedProjectScheduleSnapshot | None = None
    approver_name: str = 'Gentle Zeng'
    approver_title: str = 'Lab Manager'
    prepared_title: str = DEFAULT_LAB_TEST_TITLE
    basis_review: str = ""
    matrix_basis_conflict: bool = False
    application_notes: tuple[str, ...] = ()
    application_sources: tuple[str, ...] = ()
    matrix_revision: int | None = None

    @property
    def approver(self):
        return self.approver_name, self.approver_title

    def report_for_preparation(self, mode):
        if mode not in {'standard', 'similar'}:
            return self.report
        return replace(self.report, sample_condition=self.report.sample_condition if self.basic_confirmed else '',
                       tested_by=self.report.tested_by or self.report.project_leader,
                       prepared_by=self.report.prepared_by or self.report.project_leader)

    @property
    def signature(self):
        return digest([asdict(self.report), self.basic_confirmed])

    @property
    def table_signature(self):
        # Purpose edits and sign-off details never change the confirmed method wording.
        report = self.report
        return digest([report.confirmed_matrix_id, report.applicable_specification, report.groups])

    def startup(self, template_hash):
        # Purpose can be saved in the same interaction. Compare its own revision separately.
        facts = replace(self.report, purpose_text='', purpose_revision=0,
                        suggested_wording='', wording_id='', wording_reason='')
        return {'startup_signature': digest([asdict(facts), self.basic_confirmed, template_hash, self.warnings]),
                'purpose_revision': self.report.purpose_revision}

    @property
    def preparation_warnings(self):
        reason = self.report.wording_reason
        return list(dict.fromkeys([*self.warnings, *([reason] if reason else [])]))

    def template_identity(self):
        try:
            checksum = sha256(self.template.read_bytes()).hexdigest() if self.template else None
            return checksum, self.template_error
        except OSError as exc:
            # A disconnected template share must not prevent drafting Purpose.
            return None, f'Cannot read the approved template. Check Settings and reload. {exc}'

    def summary(self, state):
        report = self.report
        fields = [
            ('Report no.', report.report_number), ('Product', report.product_name),
            ('Test item', report.test_description), ('Samples received', report.received_samples_date),
            ('Specification', purpose_specification(report.applicable_specification)), ('Requestor', report.requestor),
        ]
        previous = last_sync(state)
        checksum, template_error = self.template_identity()
        return {
            **self.startup(checksum), 'template_sha256': checksum,
            'suggested_purpose': ('' if report.purpose_revision and not report.purpose_text.strip()
                                  else UNRESOLVED_PURPOSE if report.wording_reason else report.suggested_wording or SUGGESTED_PURPOSE),
            'resolved_purpose': generated_purpose(report),
            'fields': [{'label': label, 'value': value} for label, value in fields],
            'template_name': self.template.name if checksum else None,
            'template_error': template_error, 'basic_confirmed': self.basic_confirmed,
            'matrix_ready': bool(report.groups), 'warnings': self.preparation_warnings,
            'update_available': bool(state.outputs and previous.get('signature') != self.signature),
        }


def last_sync(state):
    # A restore resumes the selected version's inputs, even across a replacement.
    # Follow only its preparation history. Review decisions still belong to their outputs.
    resume_at = None
    for output in reversed(state.outputs):
        if resume_at and output['output_id'] != resume_at:
            continue
        evidence = output.get('evidence', {})
        resume_at = evidence.get('restored_output_id')
        if resume_at:
            continue
        if 'project_information' in evidence:
            return evidence['project_information']
        if output['operation'] == 'prepare_base':
            break
    return {}


@dataclass(frozen=True)
class PreparationInputs:
    state: ReportAuthoringState
    context: dict
    information: ProjectInformation
    template_bytes: bytes | None
    source: ReportSource | None
    baseline: dict
    identity: str
    reference: ReportSource | None = None
    equipment: dict | None = None


class WorkingReportPreparation:
    def __init__(self, authoring, prepare_word):
        self.authoring = authoring
        self.read_information = authoring.read_information
        self.prepare_word = prepare_word

    def summary(self, project_id):
        state, context = self.authoring.state(project_id)
        return self.read_information(project_id, context).summary(state)

    def template_copy(self, project_id, expected_hash):
        _, context = self.authoring.state(project_id)
        template = self.read_information(project_id, context).template
        if not template:
            raise ReportAuthoringConflict('The approved report template is unavailable. Check Settings and reload.')
        content = template.read_bytes()
        if sha256(content).hexdigest() != expected_hash:
            raise ReportAuthoringConflict('The approved report template changed. Reload before viewing it.')
        return ReportSource(expected_hash, 'template', template.name, expected_hash, len(content), ''), content

    def _inputs(self, project_id, request, *, starting_state=None):
        service = self.authoring
        if starting_state is None:
            state, context = service._editable(project_id, request.expected_revision)
        else:
            state, context = starting_state, service.project_context(project_id)
        if not context['dl_number']:
            raise ValueError('Register the project LTR before creating a Word copy.')
        info = self.read_information(project_id, context)
        samples = getattr(request, 'scope', None) == 'samples'
        if samples and (request.mode != 'update' or getattr(request, 'initialize', False)):
            raise ValueError('Sample information can only update an existing report.')
        importing = request.mode == 'import'
        initialize = getattr(request, 'initialize', False)
        if not info.template and request.mode != 'update' and not (importing and request.source_id):
            if initialize:
                raise ValueError('The approved report template is unavailable. Check Settings and retry.')
            raise ValueError(info.template_error or 'Choose the approved report template in Settings.')
        try:
            template_bytes = info.template.read_bytes() if info.template and not samples else None
        except OSError as exc:
            if initialize:
                raise ValueError('The approved report template is unavailable. Check Settings and retry.') from exc
            raise
        template_hash = sha256(template_bytes).hexdigest() if template_bytes is not None else None
        source = None
        reference = None
        baseline = {}
        if request.mode in ('update', 'import'):
            output = service._current_output(state, request.output_id)
            source = ReportSource(**output['artifact'])
            baseline = dict(last_sync(state).get('baseline', {}))
            from .wording_workflow import protected_wording
            if protected_wording(service, state, output, 1):
                baseline.pop('purpose', None)
        elif state.live is not None and state.outputs:
            service._current_output(state, request.output_id)
        if request.mode == 'similar' or (importing and request.source_id):
            if request.source_id and request.source_id.startswith(REFERENCE_REVIEW_PREFIX):
                reference, _ = service.assets.reference_review_path(project_id, request.source_id)
            else:
                reference = service._source(state, request.source_id)
            if reference.role != 'layout_reference' and not (importing and reference.role == 'original'):
                raise ValueError('Select a similar report as a layout reference.')
            if request.mode == 'similar':
                source = reference
            else:
                service.assets.read(project_id, reference)
        if source:
            service.assets.read(project_id, source)
        equipment = (service.template_equipment(state, reference)
                     if initialize and state.outputs and request.mode in {'standard', 'similar'} else None)
        identity = [project_id, state.revision, request.mode, source and asdict(source), reference,
                    info.signature, info.template, template_hash, baseline, context, info.warnings,
                    (info.approver, info.prepared_title) if request.mode in {'standard', 'similar'} else None]
        if samples:
            identity.append('samples')
        if equipment is not None:
            identity.append(equipment)
        return PreparationInputs(state, context, info, template_bytes, source, baseline, digest(identity),
                                 reference, equipment)

    def _import_source(self, inputs):
        if inputs.reference:
            return self.authoring.assets.path(inputs.state.project_id, inputs.reference)
        return None

    def _preview(self, inputs, mode, *, initial_tables=None):
        info, source = inputs.information, inputs.source
        path = self.authoring.assets.path(inputs.state.project_id, source) if source else info.template
        extra = {'reference': self._import_source(inputs)} if mode == 'import' else {}
        if initial_tables is not None:
            extra['initial_tables'] = initial_tables
        plan = self.prepare_word(path, None if mode == 'samples' else info.template, None, info.report_for_preparation(mode), mode, None, inputs.baseline,
                                 approver=info.approver, prepared_title=info.prepared_title, **extra)
        identifiers = [entry['id'] for item in plan['changes'] for entry in (item, *item.get('fields', []))]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError('Several Word locations match the same change. Check the report layout before updating.')
        checksum = sha256(inputs.template_bytes).hexdigest() if inputs.template_bytes is not None else None
        choices = (field for item in plan['changes'] for field in (item.get('fields') or [item]))
        result = {**info.startup(checksum),
                  'requires_review': mode != 'standard' or plan.get('requires_review', True)
                                     or any(not item['default'] for item in choices),
                  'source_name': source.file_name if source else info.template.name,
                  'changes': plan['changes'], 'warnings': plan['warnings'] if mode == 'samples' else [*info.preparation_warnings, *plan['warnings']]}
        if mode == 'samples' and not info.basic_confirmed:
            result['warnings'] = ['Basic Information is awaiting confirmation. Review the available project values.',
                                  *result['warnings']]
        if mode == 'import':
            result['source_name'] = inputs.reference.file_name if inputs.reference else info.template.name
        if inputs.equipment is not None:
            result['equipment'] = inputs.equipment
        return {**result, 'preview_sha256': digest([inputs.identity, result])}

    def picked_template_preview(self, project_id, revision, path, content):
        from .first_report import ReportStart
        service = self.authoring
        state, _ = service.state(project_id)
        if state.revision != revision:
            raise ReportAuthoringConflict('The report changed during selection. Refresh and choose the file again.')
        service.live.require_write(state)
        if not state.outputs:
            raise ReportAuthoringConflict('Open the report editor before initializing.')
        current = service.live.ensure_current(state)
        if current and path.samefile(current):
            raise ValueError('This is the current project report. Choose a different historical report.')
        standard = ReportStart(revision, output_id=state.outputs[-1]['output_id'], initialize=True)
        inputs = self._inputs(project_id, standard)
        same_template = path.samefile(inputs.information.template)
        if same_template and content == inputs.template_bytes:
            preview = self._preview(inputs, 'standard')
            return dict(mode='standard', source_id=None, preview=preview,
                        **self._initialization_options(inputs, preview, 'standard'))
        if same_template:
            raise ReportAuthoringConflict('The approved template changed during selection. Choose it again.')
        if current is None:
            from .first_report import preparing, proposed_name
            if preparing(state):
                location = service.live._location(state)
                replacement = state.live.get('replacement')
                target = (location.bound(replacement['binding']) if replacement else
                          location.path(proposed_name(service.live, state, inputs.information.report)))
                if target.exists() and path.samefile(target):
                    raise ValueError('This is the Word report in the project folder. Use Advanced import to continue it.')
        source = service.review_reference(project_id, file_name=path.name, content=content,
                                          expected_revision=revision)
        request = ReportStart(state.revision, mode='similar', output_id=state.outputs[-1]['output_id'],
                             source_id=source.source_id, initialize=True)
        try:
            inputs = self._inputs(project_id, request)
            preview = self._preview(inputs, request.mode)
            return dict(mode='similar', source_id=source.source_id, preview=preview,
                        **self._initialization_options(inputs, preview, request.mode))
        except Exception:
            service.assets.forget_reference_review(project_id, source.source_id)
            raise

    @staticmethod
    def _standard_initialization_key(inputs, preview, selected):
        return digest([inputs.information.signature, inputs.context, inputs.information.template,
                       sha256(inputs.template_bytes).hexdigest(), preview['changes'], preview['warnings'], sorted(selected)])

    def _initialization_options(self, inputs, preview, mode):
        from .first_report import check_template_import, initialization_choices, preparing, untouched
        state = inputs.state
        live = self.authoring.live
        if mode not in ('standard', 'similar') or not state.live or not state.outputs:
            raise ReportAuthoringConflict('Open the report editor before initializing.')
        check_template_import(live, inputs)
        selected = initialization_choices(preview)
        unchanged = False
        if mode == 'standard' and preparing(state):
            output = state.outputs[-1]
            previous = output.get('evidence', {}).get('project_information', {})
            if output['operation'] == 'prepare_base' and previous.get('mode') == 'standard':
                key = previous.get('standard_initialization')
                if key:
                    unchanged = key == self._standard_initialization_key(inputs, preview, selected)
                elif untouched(state):
                    # Older automatic starts can still match the current choices.
                    unchanged = (previous.get('signature') == inputs.information.signature
                                 and (previous.get('template') or {}).get('sha256') == sha256(inputs.template_bytes).hexdigest()
                                 and previous.get('matrix_id') == inputs.context['matrix_id']
                                 and set(previous.get('selected', [])) == set(selected))
                if unchanged:
                    self.authoring.assets.read(state.project_id, ReportSource(**output['artifact']))
        return dict(selected=selected, unchanged=unchanged, requires_confirmation=False)

    def preview(self, project_id, request):
        inputs = self._inputs(project_id, request)
        preview = self._preview(inputs, 'samples' if getattr(request, 'scope', None) == 'samples' else request.mode)
        if getattr(request, 'initialize', False):
            return {**preview, **self._initialization_options(inputs, preview, request.mode)}
        return preview

    def open_template_preview(self, project_id, request):
        """Open the proposed import without creating a report revision or writing to its folder."""
        from .first_report import check_template_import
        inputs = self._inputs(project_id, request)
        preview = self._preview(inputs, request.mode)
        if preview['preview_sha256'] != request.preview_sha256:
            raise ReportAuthoringConflict('The report, template or project information changed. Choose the template again.')
        selected = set(self._initialization_options(inputs, preview, request.mode)['selected'])
        service = self.authoring
        with TemporaryDirectory(prefix='connlab-template-preview-') as folder:
            stage = Path(folder)
            template = stage / 'template.docx'
            template.write_bytes(inputs.template_bytes)
            source = template
            if inputs.source:
                source = stage / 'reference.docx'
                source.write_bytes(service.assets.read(project_id, inputs.source))
            target = stage / 'preview.docx'
            self.prepare_word(source, template, target, inputs.information.report_for_preparation(request.mode),
                              request.mode, selected, inputs.baseline, approver=inputs.information.approver,
                              prepared_title=inputs.information.prepared_title)
            content = target.read_bytes()
        current = self._inputs(project_id, request)
        if current.identity != inputs.identity:
            raise ReportAuthoringConflict('The template preview is out of date. Choose the template again.')
        check_template_import(service.live, current)
        binding = current.state.live.get('replacement', {}).get('binding', current.state.live)
        from .first_report import retained_name
        name = binding.get('relative_path') or retained_name(service.live, current.state, current.information.report)
        artifact = ReportSource(uuid4().hex, 'working_copy', name, sha256(content).hexdigest(),
                                len(content), service._now(), current.context['dl_number'])
        service.assets.open_preview(project_id, artifact, content)

    def _initial_plan(self, inputs):
        """Freeze the template and reuse its proposed Matrix tables for both first-entry paths."""
        from .first_report import initialization_choices
        if inputs.state.outputs or not inputs.template_bytes:
            raise ReportAuthoringConflict('Refresh before preparing a new standard report.')
        options = {'initial_tables': {}}
        with TemporaryDirectory(prefix='report-preview-') as directory:
            frozen = Path(directory) / inputs.information.template.name
            frozen.write_bytes(inputs.template_bytes)
            preview = self._preview(replace(inputs, information=replace(inputs.information, template=frozen)),
                                    'standard', **options)
        return preview, tuple(initialization_choices(preview)), options

    def _prepare_selected(self, inputs, mode, path, template, target, selected, options):
        info = inputs.information
        return self.prepare_word(path, template, target, info.report_for_preparation(mode), mode, selected,
                                 inputs.baseline, approver=info.approver, prepared_title=info.prepared_title, **options)

    def _initial_inputs(self, project_id, revision, *, preserve_legacy=None):
        from .first_report import ReportStart
        # A new standard draft has no source Word. The transfer retains the actual
        # old state in History and reserves its current revision when saving.
        starting_state = replace(preserve_legacy, outputs=()) if preserve_legacy is not None else None
        inputs = self._inputs(project_id, ReportStart(revision), starting_state=starting_state)
        if inputs.state.outputs:
            raise ReportAuthoringConflict('A report is already available. Preview the current copy instead.')
        return inputs

    def initial_identity(self, project_id, revision):
        return self._initial_inputs(project_id, revision).identity

    def preview_initial(self, project_id, revision):
        """Compose without starting a draft or retaining a source. Recheck identity after rendering."""
        inputs = self._initial_inputs(project_id, revision)
        return self._render_initial(inputs), inputs.identity

    def _render_initial(self, inputs):
        _, selected, options = self._initial_plan(inputs)
        with TemporaryDirectory(prefix='connlab-initial-preview-') as directory:
            template = Path(directory) / 'template.docx'
            template.write_bytes(inputs.template_bytes)
            target = Path(directory) / 'draft.docx'
            self._prepare_selected(inputs, 'standard', template, template, target, set(selected), options)
            return target.read_bytes()

    def apply(self, project_id, request, *, defer_creation=False):
        if request.source_id and request.source_id.startswith(REFERENCE_REVIEW_PREFIX):
            from backend.shared.office_trace import event, phase, trace_scope
            with trace_scope(channel="report_preview", preview_id=request.source_id.removeprefix(REFERENCE_REVIEW_PREFIX)):
                with phase("historical_content_adoption"):
                    saved = self._apply(project_id, request, defer_creation=defer_creation)
                    event("historical_content_committed", count=len(request.selected), status="passed")
                    return saved
        return self._apply(project_id, request, defer_creation=defer_creation)

    def _apply(self, project_id, request, *, defer_creation=False):
        from .internal_state import uses_report_content

        service = self.authoring
        inputs = self._inputs(project_id, request)
        state, context, info = inputs.state, inputs.context, inputs.information
        if service.live:
            service.live.require_migrated_content(state)
        template_bytes, source = inputs.template_bytes, inputs.source
        samples = getattr(request, 'scope', None) == 'samples'
        word_mode = 'samples' if samples else request.mode
        options = {}
        if defer_creation:
            if word_mode != 'standard':
                raise ReportAuthoringConflict('Refresh before preparing a new standard report.')
            preview, choices, options = self._initial_plan(inputs)
            request = replace(request, selected=choices, preview_sha256=preview['preview_sha256'])
        else:
            preview = self._preview(inputs, word_mode)
        if preview['preview_sha256'] != request.preview_sha256:
            raise ReportAuthoringConflict('The report, template or project information changed. Preview again.')
        selected = set(request.selected)
        allowed = set()
        for item in preview['changes']:
            fields = {field['id'] for field in item.get('fields', [])}
            if item['id'] in selected and selected.intersection(fields):
                raise ValueError('Select the whole table or individual fields, not both.')
            allowed.update({item['id'], *fields})
        if not selected.issubset(allowed):
            raise ValueError('Choose only changes from this preview.')
        if state.delivery and state.delivery.get('status') != 'completed':
            raise ReportAuthoringConflict('Resume the unfinished report save before changing the working copy.')
        replacing = state.live is not None and bool(state.outputs) and request.mode in ('standard', 'similar')
        initialize = getattr(request, 'initialize', False)
        equipment = inputs.equipment
        if initialize:
            from .first_report import check_template_import
            initialization = self._initialization_options(inputs, preview, request.mode)
            if selected != set(initialization['selected']):
                raise ReportAuthoringConflict('The initialization choices changed. Start initialization again.')
            if initialization['unchanged']:
                return state
            if equipment:
                current_ids, imported_ids = equipment['current_ids'], equipment['imported_ids']
                if (current_ids and imported_ids and current_ids != imported_ids
                        and not getattr(request, 'confirm_equipment_replace', False)):
                    raise ReportAuthoringConflict('Confirm replacing the current equipment IDs with those from the selected report.')
        elif replacing and (defer_creation or not request.confirm_replace):
            raise ReportAuthoringConflict('Confirm replacement of the entire report. The previous version will be retained.')
        if (request.mode == 'import' or samples) and not selected:
            raise ValueError('Select at least one change to import.')

        # Freeze the reviewed template for this operation and keep its provenance.
        template = None
        template_source = None
        if info.template and not samples:
            template_source = ReportSource(uuid4().hex, 'template', info.template.name,
                sha256(template_bytes).hexdigest(), len(template_bytes), service._now())
            if uses_report_content(state):
                template = service.assets.stage_report(project_id, template_source, template_bytes)
            else:
                template = service.assets.retain(project_id, template_source, template_bytes)
        template_metadata = None
        if template_source:
            template_metadata = (dict(file_name=template_source.file_name, sha256=template_source.sha256)
                                 if uses_report_content(state) else asdict(template_source))
        sync = {'signature': info.signature, 'selected': sorted(selected), 'mode': request.mode,
                'template': template_metadata,
                'matrix_id': context['matrix_id'], 'preview_sha256': request.preview_sha256}
        if request.mode == 'standard':
            sync['template_origin'] = {'file_name': info.template.name, 'directory': str(info.template.parent)}
        elif request.mode == 'similar':
            sync['template_origin'] = {'file_name': source.file_name,
                                       'directory': str(Path(source.original_path).parent) if source.original_path else None}
        if (initialize or defer_creation) and request.mode == 'standard':
            sync['standard_initialization'] = self._standard_initialization_key(inputs, preview, selected)
        evidence = {'project_information': sync}
        if request.mode in {'standard','similar'}:
            from .wording_workflow import first_origins
            evidence['wording'] = first_origins(info.report, request.mode, selected)
        elif request.mode == 'update' and 'purpose' in selected:
            purpose = next(change for change in preview['changes'] if change['id'] == 'purpose')
            owned = purpose['default'] and not info.report.purpose_revision and not info.report.purpose_text.strip()
            evidence['wording'] = {'1': dict(origin='system' if owned else 'manual',
                text=purpose['proposed'], previous=purpose['current'],
                template_id=info.report.wording_id if owned else '')}
        if equipment is not None:
            evidence['equipment_seed_ids'] = equipment['imported_ids'] or equipment['current_ids']
        old_warnings = last_sync(state).get('warnings', [])
        issues = ([item for item in state.outputs[-1]['issues']
                   if item not in old_warnings or item.startswith('Historical report ·')]
                  if request.mode == 'update' else [])

        if samples:
            # A chapter edit cannot acknowledge pending changes elsewhere in the project.
            sync = dict(last_sync(state))
            evidence = {'project_information': sync, 'sample_information': {'selected': sorted(selected),
                        'preview_sha256': request.preview_sha256}}
            issues = list(state.outputs[-1]['issues'])

        def generate(path, target):
            if request.mode == 'update' and any(key.startswith('sample.') for key in selected):
                ancestors = list(service.document_review._ancestors(state, state.outputs[-1]))
                if any(output.get('evidence', {}).get('sample_grid') for output in ancestors):
                    from backend.infrastructure.office.report_authoring.chapters import WordChapters
                    from .sample_grid import carry_reviewed_cells
                    for chapter in WordChapters().inspect(path):
                        if chapter['number'] == 3:
                            carry_reviewed_cells(chapter, ancestors, preview['changes'], selected, evidence)
            result = self._prepare_selected(inputs, word_mode, path, template, target, selected, options)
            sync['baseline'] = result['baseline']
            evidence['matrix_invalidated_steps'] = result['matrix_invalidated_steps']
            if samples:
                issues.extend(warning for warning in result['warnings'] if warning not in issues)
            else:
                sync['warnings'] = list(dict.fromkeys([*info.warnings, *result['warnings']]))
                issues.extend(sync['warnings'])

        def revalidate():
            current = self._inputs(project_id, request)
            if current.identity != inputs.identity:
                raise ReportAuthoringConflict('Project information changed while writing Word. Preview again.')
            if initialize:
                check_template_import(service.live, current)

        if request.mode == 'import':
            imported = self._apply_import(inputs, selected, template, template_source, preview, revalidate)
            if inputs.reference:
                service.assets.forget_reference_review(project_id, inputs.reference.source_id)
            return imported

        if request.mode == 'update':
            operation = 'section_import' if samples else 'project_information'
            return service._updated_copy(state, context, state.outputs[-1], operation,
                state.revision, generate, revalidate, evidence, issues=issues)

        path = service.assets.path(project_id, source) if source else template
        if uses_report_content(state):
            result = service.assets.prepare_report_candidate(path, generate, revalidate)
        else:
            result = service.drafts.update(project_id, context['dl_number'], path, generate, revalidate,
                                           matrix_id=context['matrix_id'], make_current=False)
        content = result.file_path.read_bytes()
        from .first_report import retained_name
        name = retained_name(service.live, state, info.report) if state.live is not None else result.file_name
        artifact = ReportSource(result.report_revision_id, 'working_copy', name,
            sha256(content).hexdigest(), len(content), service._now(), context['dl_number'])
        if uses_report_content(state):
            service.assets.stage_report(project_id, artifact, content)
        else:
            service.assets.retain(project_id, artifact, content)
        sources = list(state.sources)
        # Keep template provenance out of the list of selectable project evidence.
        temporary_reference = source is not None and source.source_id.startswith(REFERENCE_REVIEW_PREFIX)
        if source is None or temporary_reference:
            source = replace(artifact, source_id=uuid4().hex, role='original')
            sources.append(source)
        output = {'output_id': artifact.source_id, 'artifact': asdict(artifact),
                  'base_source_id': source.source_id, 'operation': 'prepare_base',
                  'status': 'needs_review', 'issues': issues, 'evidence': evidence}
        updated = replace(state, sources=tuple(sources), base_source_id=source.source_id,
                          outputs=(*state.outputs, output))
        if uses_report_content(state) and request.mode in {'standard', 'similar'}:
            from .internal_state import persist
            output['parent_output_id'] = state.outputs[-1]['output_id']
            if request.mode == 'standard':
                evidence['initial_template'] = True
            saved = persist(service.live, state, updated, 'Imported historical content' if temporary_reference else 'Prepared report',
                            check=revalidate, content_storage=True,
                            accepted_content_source_id=source.source_id if temporary_reference else None)
            if temporary_reference:
                service.assets.forget_reference_review(project_id, inputs.reference.source_id)
            return saved
        if defer_creation or initialize or replacing:
            if replacing:
                output['live_reason'] = 'Imported similar report' if request.mode == 'similar' else 'Imported standard template'
            def check_equipment():
                if service.template_equipment(state, inputs.reference) != equipment:
                    raise ReportAuthoringConflict('The equipment list changed during the import. Choose the template again.')
            saved = service.live.prepare(state, updated, replacing=replacing,
                                         before_commit=check_equipment if equipment is not None else None)
            if temporary_reference:
                service.assets.forget_reference_review(project_id, inputs.reference.source_id)
            return saved
        return service._commit_internal(updated, state.revision)

    def _apply_import(self, inputs, selected, template, template_source, preview, revalidate):
        service, state = self.authoring, inputs.state
        reference = inputs.reference or template_source
        samples = {}
        for item in preview['changes']:
            if item['id'] in selected and 'sample_target' in item:
                row, source = item['sample_target'], item['sample_source']
                if samples.setdefault(row, source) != source:
                    raise ValueError(f'Select one source row for sample {row}.')
        choices = [dict(id=entry['id'], label=entry['label'], proposed=entry['proposed'])
                   for item in preview['changes'] for entry in (item, *item.get('fields', []))
                   if entry['id'] in selected]
        evidence = {'section_import': dict(source_id=reference.source_id, file_name=reference.file_name,
                                           sha256=reference.sha256, selected=sorted(selected),
                                           choices=choices,
                                           preview_sha256=preview['preview_sha256'])}

        def generate(path, target):
            self.prepare_word(path, template, target, inputs.information.report, 'import', selected,
                              inputs.baseline, reference=self._import_source(inputs))
            evidence.update(service.live.compare(path, target, inputs.context['steps']))

        return service._updated_copy(state, inputs.context, state.outputs[-1], 'section_import',
                                     state.revision, generate, revalidate, evidence)
