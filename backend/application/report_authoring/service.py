"""Prepare project-specific report evidence and decisions, without publishing reports."""
from dataclasses import replace, asdict
from datetime import datetime, timezone
from hashlib import sha256
from uuid import uuid4
from . import retest_evidence
from .submission import save_metadata
from .photo_evidence import active_photos, photo_dependencies
from backend.application.matrix_result_intent import resistance_issue
from backend.domain.force_semantics import force_direction, force_directions, force_issue
import json
from backend.domain.report_authoring import (
    ReportAuthoringState, ReportSource, ReportMapping, ReportAuthoringConflict,
    SOURCE_ROLES, validate_mapping,
)


class ReportAuthoringService:
    def __init__(self, *, repository, assets, inspect_upload, project_context, drafts=None, writer=None, results=None, result_writer=None, photos=None, customer=None, sections=None, tools_packages=None, batch_writer=None, inventory=None, document_inspector=None, visual_renderer=None, delivery_workspace=None, delivery_receipts=None, delivery_files=None, read_information=None):
        self.read_information = read_information
        self.preparation = None
        self.live = None
        self.repository = repository
        self.assets = assets
        self.inspect_upload = inspect_upload
        self.project_context = project_context
        self.drafts = drafts
        self.writer = writer
        self.results = results
        self.result_writer = result_writer
        from backend.application.report_authoring.force_workbook import ForceWorkbook
        self.force_workbook = ForceWorkbook(self)
        self.photos = photos
        self.customer = customer
        self.sections = sections
        self.tools_packages = tools_packages
        self.inventory = inventory
        from backend.application.report_authoring.assembly import ReportAssembly
        self.assembly = ReportAssembly(self, batch_writer)
        from backend.application.report_authoring.document_review import ReportDocumentReview
        from backend.application.report_authoring.photo_plan import ReportPhotoPlan
        self.document_review = ReportDocumentReview(self, document_inspector, visual_renderer)
        self.photo_plan = ReportPhotoPlan(self)
        from backend.application.report_authoring.delivery import ReportDelivery
        self.delivery = ReportDelivery(self, delivery_workspace, delivery_receipts, delivery_files)

    def state(self, project_id):
        context = self.project_context(project_id)
        state = self.repository.get(project_id)
        # A Matrix change never silently re-confirms a previously mapped result.
        layouts = {source.source_id for source in state.sources if source.role == 'layout_reference'}
        mappings = tuple(replace(item, status="pending") if item.source_id in layouts or
                         (item.matrix_id and item.matrix_id != context["matrix_id"]) else item
                         for item in state.mappings)
        current = replace(state, mappings=mappings)
        from .worksheet_coverage import stamp
        fingerprint = self._review_context_sha256(current, context, self._llcr_review_context(current, context),
                                                  stamp(self, current, context) if current.customer_outputs else '')
        outputs = []
        for output in current.customer_outputs:
            recorded = output.get('recorded_audit') or output.get('audit')
            if recorded and recorded.get('review_context_sha256') != fingerprint:
                issue = {'code': 'review_context_changed', 'location': 'review', 'message':
                    'The Matrix, report copy, source version or report decisions changed after this check. Review the current evidence and check again.', 'sha256': None}
                outputs.append({**output, 'status': 'needs_review', 'recorded_audit': recorded,
                    'audit': {**recorded, 'passed': False, 'issues': [*recorded['issues'], issue]}})
            else:
                outputs.append(output)
        plan = current.assembly_plan
        if plan and plan.get('status') == 'prepared' and not self.assembly.is_current(current, context, plan):
            plan = {**plan, 'can_apply': False, 'issues': [*plan['issues'],
                'Report sources or decisions changed after preview. Prepare a new batch preview.']}
        return replace(current, customer_outputs=tuple(outputs), assembly_plan=plan), context

    def _editable(self, project_id, expected_revision, *, saved_content_only=False):
        state, context = self.state(project_id)
        if state.revision != expected_revision:
            raise ReportAuthoringConflict("Report sources changed. Reload before saving.")
        if (self.live and state.live is not None
                and not (saved_content_only and state.live.get('document_content'))):
            self.live.ensure_current(state)
        return state, context

    def _commit_internal(self, state, expected_revision, *, before_commit=None):
        if self.live and state.live is not None:
            return self.live.commit(state, expected_revision, before_commit=before_commit)
        if before_commit:
            if self.live:
                self.live.require_write(state)
            return self.repository.save_with_file(state, expected_revision, before_commit)
        return save_metadata(self, state, expected_revision)

    def coverage(self, project_id):
        from .first_report import preparing
        state, context = self.state(project_id)
        if self.live and state.live is not None:
            self.live.ensure_current(state)
        if preparing(state):
            # Matrix only credits evidence written to an actual project report.
            state = self.live.published_state(state)
        return self.working_coverage(state, context)

    def working_coverage(self, state, context):
        """Compute against the supplied retained branch, including an unpublished draft."""
        from .worksheet_coverage import include
        from .llcr_projection import describe_dataset
        dataset, reason = self.sections.current_llcr_dataset(state.project_id, context['matrix_id']) if self.sections else (
            None, 'No confirmed LLCR dataset is available.')
        result, issues, _ = self.retained_coverage(state, context, dataset)
        include(self, state, context, result, issues)
        return {**result, 'llcr_dataset': describe_dataset(dataset) if dataset else None,
                'llcr_unavailable_reason': reason}

    def retained_coverage(self, state, context, dataset, *, only_keys=None, exclude_retired=False):
        """File-backed decisions before worksheet and publication checks are overlaid."""
        from .coverage import report_coverage
        from .delivery_scope import step_key
        from .llcr_projection import coverage_results, previously_applied_entries, word_coverage
        errors = retest_evidence.retained_errors(self, state, context, dataset) if state.results or dataset else {}
        verified_source_ids = set()
        for result in state.results:
            if only_keys is not None and step_key(result['target']) not in only_keys:
                continue
            try:
                self._retained_result(state, context, result['result_id'], verified_source_ids)
            except (ValueError, LookupError, OSError) as exc:
                errors[result['result_id']] = str(exc) if isinstance(exc, ValueError) else 'Retained result source is unavailable. Review its source copy.'
        projected = coverage_results(dataset) if dataset else ()
        active, history = self._result_adoptions(state, track_history=exclude_retired)
        applied, issues, stale = word_coverage(state, dataset, projected,
            getattr(self.sections, 'dataset_store', None), active)
        if exclude_retired:
            # An old selection may still be available for reassembly. It cannot
            # silently become a fresh engineering decision after Word was edited.
            history.update(previously_applied_entries(state.outputs, dataset))
            for key in history.difference(applied):
                errors.setdefault(key, 'Review the former result after its Word row was replaced.')
        if only_keys is not None:
            context = dict(context, steps=[step for step in context['steps'] if step_key(step) in only_keys])
        result = report_coverage(state, context, applied_result_ids=applied,
            result_errors=errors, projected_results=projected, stale_projected=stale, dataset_issues=issues)
        return result, issues, set(applied) | {item['result_id'] for item in stale}

    def add_source(self, project_id, *, role, file_name, content, expected_revision, source_locator="", original_path=""):
        state, context = self._editable(project_id, expected_revision)
        self._require_persistent_role(state, role)
        if self.live:
            self.live.require_unlocked(state)
        source = self._source_candidate(state, context, role, file_name, content, source_locator)
        if source is None:
            return state
        if original_path:
            source = replace(source, original_path=original_path)
        self.assets.retain(project_id, source, content)
        return save_metadata(self, self._with_source(state, source), expected_revision)

    def _require_persistent_role(self, state, role):
        from .internal_state import uses_report_content

        if role in {"layout_reference", "original"}:
            if self.live:
                self.live.require_migrated_content(state)
            if uses_report_content(state):
                raise ValueError("Use Advanced import for historical content or Import published report for a signed report.")

    def add_temperature_results_folder(self, project_id, *, manifest, source_name, source, summary_name, summary,
                                       expected_revision):
        name, content = self.tools_packages.retain_temperature_folder(manifest, source_name, source, summary_name, summary)
        return self.add_source(project_id, role='tools_result_package', file_name=name, content=content,
                               expected_revision=expected_revision)

    def review_reference(self, project_id, *, file_name, content, expected_revision):
        from backend.infrastructure.files.report_authoring_assets import REFERENCE_REVIEW_PREFIX
        from backend.shared.office_trace import event, phase, trace_scope

        reference_id = uuid4().hex
        with trace_scope(channel="report_preview", preview_id=reference_id), phase("historical_source_review"):
            state, context = self._editable(project_id, expected_revision)
            if self.live:
                self.live.require_write(state)
            report_dl = self.inspect_upload(file_name, content, "layout_reference", context["dl_number"])
            source = ReportSource(REFERENCE_REVIEW_PREFIX + reference_id, "layout_reference", file_name,
                                  sha256(content).hexdigest(), len(content), self._now(), report_dl)
            self.assets.stage_reference_review(project_id, source, content)
            event("historical_source_staged", size_bytes=len(content))
        return source

    def _source_candidate(self, state, context, role, file_name, content, source_locator):
        if role not in SOURCE_ROLES:
            raise ValueError("Choose a supported report source role.")
        report_dl = self.inspect_upload(file_name, content, role, context["dl_number"])
        if role == 'tools_result_package':
            self.tools_packages.inspect(content)
        digest = sha256(content).hexdigest()
        family = (role, file_name.casefold(), source_locator)
        latest = next((item for item in reversed(state.sources) if self._source_family(item) == family), None)
        # Selecting historical bytes is a new source version, not a no-op:
        # deduplicate only against this origin's current version.
        if latest is not None and latest.sha256 == digest:
            return None
        return ReportSource(uuid4().hex, role, file_name, digest, len(content), self._now(), report_dl, source_locator)

    @staticmethod
    def _source_family(source):
        return source.role, source.file_name.casefold(), source.source_locator

    def _with_source(self, state, source):
        previous = {item.source_id for item in state.sources if self._source_family(item) == self._source_family(source)}
        mappings = tuple(replace(item, status="pending", confirmed_by="", confirmed_at="")
                         if item.source_id in previous else item for item in state.mappings)
        return replace(state, sources=(*state.sources, source), mappings=mappings)

    def retain_inventory(self, project_id, request):
        state, context = self._editable(project_id, request['expected_revision'])
        if self.live:
            self.live.require_unlocked(state)
        prepared, total, updated = [], 0, state
        for item in request['items']:
            self._require_persistent_role(state, item['role'])
            data = self.inventory.read_selected(project_id, root_token=request['root_token'],
                relative_path=item['relative_path'], file_token=item['file_token'])
            total += len(data['content'])
            if total > 256 * 1024 * 1024:
                raise ValueError('Select report sources totaling no more than 256 MB per batch.')
            source = self._source_candidate(updated, context, item['role'], data['file_name'],
                                            data['content'], data['source_locator'])
            if source is not None:
                prepared.append((source, data['content']))
                updated = self._with_source(updated, source)
        # Validate every selected format/role/package before any durable revision.
        # One save avoids a successful prefix surviving a later validation failure.
        if not prepared:
            return state
        for source, content in prepared:
            self.assets.retain(project_id, source, content)
        return save_metadata(self, updated, state.revision)

    def save_mapping(self, project_id, *, expected_revision, mapping_id="", **values):
        state, context = self._editable(project_id, expected_revision)
        source = self._source(state, values["source_id"])
        if source.role == 'layout_reference' and values.get('status') == 'confirmed':
            raise ValueError('Choose project evidence for this mapping. A historical layout is for formatting and wording only.')
        self.assets.read(project_id, source)
        existing = next((item for item in state.mappings if item.mapping_id == mapping_id), None)
        if mapping_id and existing is None:
            raise LookupError("Report mapping not found in this project.")
        status = values.get("status", "pending")
        author = values.pop("confirmed_by", "Lab User").strip()
        if status == "confirmed" and not author:
            raise ValueError("A confirmed decision needs the confirming operator's name.")
        mapping = ReportMapping(mapping_id or uuid4().hex, **values,
            matrix_id=context["matrix_id"] if values.get("group_id") else "",
            confirmed_by=author if status == "confirmed" else "", confirmed_at=self._now() if status == "confirmed" else "")
        validate_mapping(mapping)
        if mapping.group_id or mapping.row_id or mapping.step_token:
            if not any(option["group_id"] == mapping.group_id and option["row_id"] == mapping.row_id and
                       option["step_token"] == mapping.step_token for option in context["steps"]):
                raise ValueError("Choose a Group and Step from the current confirmed Matrix.")
        mappings = tuple(item for item in state.mappings if item.mapping_id != mapping.mapping_id) + (mapping,)
        return save_metadata(self, replace(state, mappings=mappings), expected_revision)

    def source_content(self, project_id, source_id):
        state, _ = self.state(project_id)
        source = self._source(state, source_id)
        return source, self.assets.read(project_id, source)

    def select_base(self, project_id, source_id, expected_revision, *, confirm_replace=False):
        state, context = self._editable(project_id, expected_revision)
        source = self._source(state, source_id)
        if self.live and state.live is not None:
            return self.live.select(state, context, source, confirm_replace)
        if source.role not in {"original", "layout_reference"}:
            raise ValueError("Select an Internal Report original or an approved layout reference.")
        if not context["dl_number"]:
            raise ValueError("Confirm this project's DL number before preparing a report copy.")
        self.assets.read(project_id, source)
        if state.base_source_id == source_id and state.outputs:
            self.assets.read(project_id, ReportSource(**state.outputs[-1]['artifact']))
            return state
        issues = []
        def generate(input_path, output_path):
            issues.extend(self.writer.prepare(input_path, output_path, source_dl=source.report_dl,
                project_dl=context["dl_number"], reference=source.role == "layout_reference") or [])
        def revalidate():
            self.assets.read(project_id, source)
            current, now = self._editable(project_id, expected_revision)
            if now != context:
                raise ReportAuthoringConflict("Project authority changed while preparing the report copy.")
        result = self.drafts.update(project_id, context["dl_number"], self.assets.path(project_id, source),
            generate, revalidate, matrix_id=context["matrix_id"], make_current=False)
        content = result.file_path.read_bytes()
        artifact = ReportSource(result.report_revision_id, "working_copy", result.file_name,
            sha256(content).hexdigest(), len(content), self._now(), context["dl_number"])
        self.assets.retain(project_id, artifact, content)
        output = self._base_record(state, context, source, artifact, issues)
        return self._commit_internal(replace(state, base_source_id=source_id, outputs=(*state.outputs, output)), expected_revision)

    def _base_record(self, state, context, source, artifact, issues):
        project_id = state.project_id
        output = {"output_id": artifact.source_id, "artifact": asdict(artifact), "base_source_id": source.source_id,
            "status": "needs_review", "issues": issues, "operation": "prepare_base"}
        from backend.application.report_authoring.force_adoption import reconcile, electrical_reconciliation
        reconciliation = reconcile(self, state, context, self.assets.path(project_id, artifact))
        electrical = electrical_reconciliation(self, state, context, self.assets.path(project_id, artifact))
        if reconciliation or electrical:
            from backend.application.report_authoring.word_verdicts import reconcile as reconcile_verdicts
            verdicts = reconcile_verdicts(self, state, self.assets.path(project_id, artifact), [*reconciliation, *electrical])
            output["evidence"] = {"force_reconciliation":reconciliation, "electrical_reconciliation":electrical, 'word_verdicts':verdicts}
        if source.role == 'original':
            from backend.application.report_authoring.llcr_projection import reconcile_dataset
            llcr = reconcile_dataset(self,state,context,self.assets.path(project_id,artifact),source.sha256)
            if llcr:
                output.setdefault('evidence',{})['llcr_dataset_reconciliation'] = llcr
        return output

    def output_content(self, project_id, output_id):
        state, _ = self.state(project_id)
        from .revision_archive import archived_outputs
        output = next((item for item in (*state.outputs, *state.customer_outputs, *archived_outputs(state))
                       if item["output_id"] == output_id), None)
        if output is None:
            raise LookupError("Report copy not found in this project.")
        artifact = ReportSource(**output["artifact"])
        if artifact.role in {'working_copy', 'customer_copy'} and (state.live or {}).get('internal'):
            from .submission import formal_report_asset
            role = 'internal' if artifact.role == 'working_copy' else 'customer'
            reviewed = formal_report_asset(self, state, output_id, role=role)
            if reviewed is None and role == 'internal':
                origin = next((item for item in state.live.get('imported_issued', ())
                               if item['source_id'] == output['base_source_id']
                               and item['sha256'] == artifact.sha256), None)
                if origin:
                    reviewed = replace(self._source(state, origin['source_id']), file_name=artifact.file_name)
            artifact = reviewed or artifact
        return artifact, self.assets.read(project_id, artifact)

    def open_output(self, project_id, output_id):
        state = self.repository.get(project_id)
        if self.live and state.live is not None:
            if state.outputs and state.outputs[-1]['output_id'] == output_id:
                return self.live.open(state)
            customer = next((copy for copy in state.customer_outputs if copy['output_id'] == output_id), None)
            if customer and not self.live.release(state)['protected']:
                self.live.require_write(state)
                if not customer.get('external_word'):
                    self.live.ensure_current(state)
                return self.live.files.open_editable(self.delivery.current_customer_path(state, customer))
        artifact, content = self.output_content(project_id, output_id)
        self.assets.open_preview(project_id, artifact, content)

    def adopt_current(self, project_id, request):
        state, context = self._editable(project_id, request['expected_revision'])
        if state.outputs:
            raise ReportAuthoringConflict('A working copy is already selected. Continue editing it or explicitly choose another base.')
        source, content = self.sections.read_source(project_id, request['source_sha256'], request['source_mode'])
        dl = self.inspect_upload(source.file_name, content, 'original', context['dl_number'])
        retained = ReportSource(uuid4().hex, 'original', source.file_name, sha256(content).hexdigest(),
            len(content), self._now(), dl)
        self.assets.retain(project_id, retained, content)
        def revalidate():
            now, _ = self.sections.read_source(project_id, request['source_sha256'], request['source_mode'])
            if now.file_path != source.file_path:
                raise ReportAuthoringConflict('The selected report location changed while preparing its copy.')
            _, current_context = self._editable(project_id, request['expected_revision'])
            if current_context != context:
                raise ReportAuthoringConflict('Project authority changed while preparing the report copy.')
        import shutil
        generated = self.drafts.update(project_id, context['dl_number'], self.assets.path(project_id, retained),
            shutil.copy2, revalidate, matrix_id=context['matrix_id'], make_current=False)
        artifact = ReportSource(generated.report_revision_id, 'working_copy', generated.file_name,
            retained.sha256, len(content), self._now(), dl)
        self.assets.retain(project_id, artifact, content)
        record = {'output_id': artifact.source_id, 'artifact': asdict(artifact), 'base_source_id': retained.source_id,
            'operation': 'prepare_base', 'status': 'needs_review', 'issues': [],
            'evidence': {'source_mode': source.mode, 'source_sha256': retained.sha256}}
        from backend.application.report_authoring.llcr_projection import reconcile_dataset
        llcr = reconcile_dataset(self,state,context,self.assets.path(project_id,artifact),retained.sha256)
        if llcr:
            record['evidence']['llcr_dataset_reconciliation'] = llcr
        return self._commit_internal(replace(state, sources=(*state.sources, retained), base_source_id=retained.source_id,
            outputs=(*state.outputs, record)), request['expected_revision'])

    def _section_copy(self, project_id, request):
        state, context = self._editable(project_id, request['expected_revision'])
        if not state.outputs:
            raise ValueError('Select a report working copy first.')
        output = self._current_output(state, state.outputs[-1]['output_id'])
        if output['artifact']['sha256'] != request['expected_sha256']:
            raise ReportAuthoringConflict('The selected working copy changed. Reload before updating.')
        return state, context, output

    def update_llcr_copy(self, project_id, request):
        state, context, output = self._section_copy(project_id, request)
        generate, revalidate, evidence = self.sections.llcr(project_id, request['dataset_revision_id'], context['matrix_id'])
        return self._updated_copy(state, context, output, 'llcr_update', request['expected_revision'],
            generate, revalidate, evidence)

    @staticmethod
    def _equipment_ancestors(state, output):
        if (state.live or {}).get('current_workspace'):
            yield output
            return
        by_id = {item['output_id']: item for item in state.outputs}
        seen = set()
        while output and output['output_id'] not in seen:
            seen.add(output['output_id'])
            evidence = output.get('evidence', {})
            if restored := evidence.get('restored_output_id'):
                output = by_id.get(restored)
                continue
            yield output
            if output['operation'] == 'prepare_base':
                break
            output = by_id.get(output.get('parent_output_id'))

    def equipment_seed(self, project_id, expected_revision):
        state, _ = self._editable(project_id, expected_revision)
        if not state.outputs:
            raise ValueError('Select a report working copy first.')
        return self._equipment_seed(state)

    def _equipment_seed(self, state):
        base = None
        for item in self._equipment_ancestors(state, state.outputs[-1]):
            evidence = item.get('evidence', {})
            if 'report_ids' in evidence:
                return ()
            if 'equipment_seed_ids' in evidence:
                return tuple(evidence['equipment_seed_ids'])
            base = item
        options = {'internal': True} if (state.live or {}).get('internal') else {}
        project_ids = self.sections.equipment_seed(state.project_id, **options)
        if project_ids is not None:
            return project_ids
        if not base or base.get('evidence', {}).get('project_information', {}).get('mode') != 'similar':
            return ()
        source = self._source(state, base['base_source_id'])
        if source.role != 'layout_reference':
            return ()
        return self._retained_equipment_ids(state.project_id, source)

    def _retained_equipment_ids(self, project_id, source):
        self.assets.read(project_id, source)
        return self.sections.equipment_reader.report_ids(self.assets.path(project_id, source))

    def template_equipment(self, state, reference):
        artifact = ReportSource(**state.outputs[-1]['artifact'])
        current = self._retained_equipment_ids(state.project_id, artifact) or self._equipment_seed(state)
        imported = self._retained_equipment_ids(state.project_id, reference) if reference else ()
        return {'current_ids': list(current), 'imported_ids': list(imported)}

    def inspect_equipment_ids(self, project_id, content):
        self.project_context(project_id)
        return self.sections.equipment_reader.inspect_ids(content)

    @staticmethod
    def equipment_ids(values):
        from backend.application.equipment_report_update_service import EQUIPMENT_IDS_HELP, normalize_equipment_id

        if not isinstance(values, list) or any(not isinstance(value, str) for value in values):
            raise ValueError('Provide a list of equipment IDs.')
        normalized = tuple(normalize_equipment_id(value) for value in values)
        if None in normalized:
            raise ValueError(EQUIPMENT_IDS_HELP)
        return tuple(dict.fromkeys(normalized))

    def update_equipment_copy(self, project_id, request, *, content=None, references_text=None, report_ids=None):
        if report_ids is not None:
            try:
                values = json.loads(report_ids)
            except ValueError as exc:
                raise ValueError('Provide a list of equipment IDs.') from exc
            report_ids = self.equipment_ids(values)
            if content is not None or references_text is not None:
                raise ValueError('Choose the report equipment IDs or a legacy equipment selection.')

        state, context, output = self._section_copy(project_id, request)
        retained, source = False, None
        if report_ids is None and content is None and not references_text:
            for previous in self._equipment_ancestors(state, output):
                evidence = previous.get('evidence', {})
                if previous['operation'] == 'equipment_update' or (
                        previous['operation'] == 'incremental_save' and 'report_ids' in evidence):
                    if 'report_ids' in evidence:
                        report_ids = tuple(evidence['report_ids'])
                        break
                    if evidence.get('equipment_source_id'):
                        source = self._source(state, evidence['equipment_source_id'])
                        content = self.assets.read(project_id, source)
                    references_text = evidence.get('references_text')
                    retained = True
                    break
        options = {'internal': True} if (state.live or {}).get('internal') else {}
        plan = self.sections.equipment(project_id, content=content, references_text=references_text, **options,
                                       catalog_sha256=request.get('catalog_sha256'),
                                       replace_reviewed=request.get('replace_reviewed', False),
                                       retained=retained, report_ids=report_ids)
        if plan is None:
            return None
        generate, revalidate, evidence = plan
        if content is not None and source is None:
            self.inspect_upload('EquipmentID.docx', content, 'evidence', context['dl_number'])
            source = ReportSource(uuid4().hex, 'evidence', 'EquipmentID.docx', sha256(content).hexdigest(), len(content), self._now())
            self.assets.retain(project_id, source, content)
            state = replace(state, sources=(*state.sources, source))
        evidence.update(equipment_source_id=source.source_id if source else None, references_text=references_text)
        return self._updated_copy(state, context, output, 'equipment_update', request['expected_revision'],
            generate, revalidate, evidence, before_commit=revalidate if report_ids is not None else None)

    def source_table(self, project_id, source_id, sheet_name=None):
        source, content = self.source_content(project_id, source_id)
        return self.results.table(content, source.file_name, sheet_name)

    def source_region(self, project_id, source_id):
        source, content = self.source_content(project_id, source_id)
        if source.role != 'evidence' or not source.file_name.lower().endswith('.docx'):
            raise ValueError('Choose a retained supporting DOCX report.')
        return self.results.linked_regions.inspect(content)

    def source_package(self, project_id, source_id):
        source, content = self.source_content(project_id, source_id)
        if source.role != 'tools_result_package':
            raise ValueError('Choose a retained Tools result package.')
        package = self.tools_packages.inspect(content)
        entries = []
        for entry in package['entries']:
            value = {key: item for key, item in entry.items() if key != 'data'}
            if entry['kind'] == 'temperature':
                points = entry['data']['analysis']['points']
                value.update(sample_count=len(points[-1]['sample_maxima']), sample_ids=entry['data']['sample_ids'])
            entries.append(value)
        return {'kind': package['kind'], 'project_hint': package['project_hint'], 'entries': entries,
            'sources': [{key: item for key, item in source.items() if key != 'content'} for source in package['sources']],
            'summary': {key: item for key, item in package['summary'].items() if key != 'content'}}

    def _package_result(self, state, context, source, request):
        package = self.tools_packages.inspect(self.assets.read(state.project_id, source))
        entry = next((item for item in package['entries'] if item['entry_id'] == request.get('package_entry_id')), None)
        if entry is None or entry['kind'] != request['kind']:
            raise ValueError('Choose an available package result with its original measurement kind.')
        if not entry['supported_for_report']:
            raise ValueError(entry['reason'])
        hint = package['project_hint']
        if hint and hint.casefold() != context['dl_number'].casefold() and not request.get('source_project_confirmed'):
            raise ValueError('The Tools package names another LTR. Confirm its applicability to this project before mapping it.')
        data = entry['data']
        if entry['kind'] == 'temperature':
            identities = [item.strip() for item in request.get('sample_ids', [])]
            count = len(data['analysis']['points'][-1]['sample_maxima'])
            if identities and (len(identities) != count or len(set(identities)) != count or not all(identities)):
                raise ValueError('Temperature sample identities must be unique and match the retained channel groups.')
            data = {**data, 'sample_ids': identities or data['sample_ids']}
        return {**data, 'tools_package': {'entry_id': entry['entry_id'], 'project_hint': hint,
            'summary_sha256': package['summary']['sha256'],
            'sources': [{key: value for key, value in item.items() if key != 'content'} for item in package['sources']]}}

    def preview_result(self, project_id, request):
        state, context = self._editable(project_id, request["expected_revision"])
        source = self._source(state, request["source_id"])
        semantic = request['kind'] in {'electrical', 'resistance_stages'}
        adopted = request['kind'] in {'external_reference', 'linked_temperature'}
        if source.role != request["kind"] and source.role != 'tools_result_package' and not ((semantic or adopted) and source.role in {'evidence', 'cr'}):
            raise ValueError("Choose a source retained with the matching measurement role.")
        target = next((step for step in context["steps"] if all(step[key] == request[key] for key in ("group_id", "row_id", "step_token"))), None)
        if target is None:
            raise ValueError("Choose the result's Group and Step from the current confirmed Matrix.")
        if request["outcome"] != "pending" and not request["acceptance_reason"].strip():
            raise ValueError("Record this project's acceptance evidence before confirming an outcome.")
        adoption = request.get('adoption')
        if adopted and not adoption:
            raise ValueError('Record the source report/version, exact location and scope adopted for this project.')
        if adoption and adoption['confirmed'] and not adoption['applicability_reason'].strip():
            raise ValueError('Explain why the referenced result applies to these project samples and conditions.')
        if adopted and request['outcome'] != 'pending' and not adoption['confirmed']:
            raise ValueError('Unconfirmed applicability cannot inherit an external report outcome.')
        if source.role == 'tools_result_package':
            data = self._package_result(state, context, source, request)
        else:
            if request.get('package_entry_id'):
                raise ValueError('Package entries require a retained Tools result package.')
            data = self.results.preview(self.assets.read(project_id, source), source.file_name, request)
        if request['kind'] in {'cr', 'resistance_stages'} and (issue := resistance_issue(context, target, data)):
            raise ValueError(issue)
        if semantic:
            if request['outcome'] != 'pending' and (data['missing'] or not data['selection_confirmed']):
                raise ValueError('Missing measurements or unconfirmed stage/column selections cannot be given a report outcome. Keep the decision pending.')
            if request['kind'] == 'electrical' and any(
                    (row.get('voltage_v') or row.get('duration_s')) and not row.get('condition_locator', '').strip() for row in data['rows']):
                raise ValueError('Record the source location for the confirmed electrical voltage and duration.')
        if adoption:
            data = {**data, 'adoption': {**adoption, 'project_id': project_id, 'project_dl': context['dl_number'],
                'source_sha256': source.sha256, 'confirmed_by': request['confirmed_by'] if adoption['confirmed'] else ''}}
            data['adoption_notes'] = [f"Reference: {adoption['report_identity']} / {adoption['source_version']} — {adoption['source_locator']}",
                f"Adopted scope for {context['dl_number']}: {adoption['adopted_scope']}",
                f"Applicability basis: {adoption['applicability_reason']}",
                *([f"Source adverse observations: {adoption['adverse_observations']}"] if adoption['adverse_observations'] else []),
                *([f"Source observations: {adoption['source_observations']}"] if adoption['source_observations'] else []),
                *(['Native curves use frozen source caches; external workbook links are not retained or recalculated.'] if data.get('frozen_chart_count') else [])]
        profile = {key: value for key, value in request.items() if key != "preview_sha256"}
        result = {"kind": request["kind"], "source_id": source.source_id, "source_sha256": source.sha256,
            "matrix_id": context["matrix_id"], "target": target, "profile": profile, "data": data,
            "outcome": request["outcome"], "acceptance_reason": request["acceptance_reason"]}
        if issue := force_issue(target, result):
            raise ValueError(issue)
        if direction := force_direction(result):
            # Scope the ordinary appendix and summary paragraph to this direction, preserving Word notes.
            result['data'] = {**data, 'workbook_component': direction}
        limits = retest_evidence.report_limits(self, project_id, context['matrix_id'], context=context, state=state)
        if completion := retest_evidence.check_source(limits, target, source.sha256, data=data, context=context):
            result['retest_completion'] = completion
        result["preview_sha256"] = sha256(json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()
        return result

    def confirm_result(self, project_id, request):
        preview = self.preview_result(project_id, request)
        if preview["preview_sha256"] != request.get("preview_sha256"):
            raise ReportAuthoringConflict("The reviewed result inputs changed. Preview and confirm again.")
        state, _ = self._editable(project_id, request["expected_revision"])
        result = {**preview, "result_id": uuid4().hex, "confirmed_at": self._now(), "confirmed_by": request["confirmed_by"]}
        return save_metadata(self, replace(state, results=(*state.results, result)), request["expected_revision"])

    def preview_facts(self, project_id, request):
        state, _ = self._editable(project_id, request["expected_revision"])
        output = self._current_output(state, request["output_id"])
        artifact = ReportSource(**output["artifact"])
        self.assets.read(project_id, artifact)
        replacements = []
        mappings = []
        applied = {}
        for previous in reversed(state.outputs):
            if previous['operation'] == 'prepare_base':
                break
            for snapshot in previous.get('evidence', {}).get('mapping_snapshots', []):
                applied.setdefault(snapshot['mapping_id'], snapshot)
        for mapping_id in request["mapping_ids"]:
            mapping = next((item for item in state.mappings if item.mapping_id == mapping_id), None)
            if mapping is None or mapping.status != "confirmed" or mapping.kind not in {"identity", "specification"} or not mapping.report_text.strip():
                raise ValueError("Select confirmed project/specification mappings with the exact old report text.")
            self.assets.read(project_id, self._source(state, mapping.source_id))
            snapshot = applied.get(mapping_id)
            if snapshot and all(snapshot.get(key, 'unspecified' if key == 'fact_role' else None) == getattr(mapping, key)
                    for key in ('source_id', 'report_text', 'value', 'fact_role', 'report_target')):
                continue
            replacements.append({'old': mapping.report_text, 'new': mapping.value, 'target': mapping.report_target})
            mappings.append(asdict(mapping))
        if not replacements:
            return {'output_sha256': artifact.sha256, 'changes': [], 'mapping_ids': [], 'mapping_snapshots': [],
                'preview_sha256': sha256((artifact.sha256 + ':no_changes').encode()).hexdigest()}
        changes = self.writer.preview_facts(self.assets.path(project_id, artifact), replacements)
        result = {"output_sha256": artifact.sha256, "changes": changes, "mapping_ids": [item['mapping_id'] for item in mappings],
                  'mapping_snapshots': mappings}
        result["preview_sha256"] = sha256(json.dumps(result, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        return result

    def apply_facts(self, project_id, request):
        preview = self.preview_facts(project_id, request)
        if request.get("preview_sha256") != preview["preview_sha256"]:
            raise ReportAuthoringConflict("Report text or confirmed facts changed. Review the replacement preview again.")
        state, context = self._editable(project_id, request["expected_revision"])
        output = self._current_output(state, request["output_id"])
        if not preview['changes']:
            return state
        replacements = [{key: item[key] for key in ('old', 'new', 'target') if key in item} for item in preview['changes']]
        return self._updated_copy(state, context, output, "confirmed_facts", request["expected_revision"],
            lambda source, target: self.writer.apply_facts(source, target, replacements),
            lambda: self.preview_facts(project_id, request), {"mapping_ids": preview['mapping_ids'], 'mapping_snapshots': preview['mapping_snapshots']})

    def fact_targets(self, project_id, output_id, expected_revision, old_text):
        state, _ = self._editable(project_id, expected_revision)
        output = self._current_output(state, output_id)
        artifact = ReportSource(**output['artifact'])
        self.assets.read(project_id, artifact)
        return self.writer.fact_targets(self.assets.path(project_id, artifact), old_text)

    def result_targets(self, project_id, output_id, result_id, expected_revision):
        state, context = self._editable(project_id, expected_revision)
        output = self._current_output(state, output_id)
        result = self._confirmed_result(state, context, result_id)
        artifact = ReportSource(**output["artifact"])
        self.assets.read(project_id, artifact)
        return {**self.result_writer.inspect(self.assets.path(project_id, artifact), result),
                "output_sha256": artifact.sha256, "result_id": result_id}

    def apply_result(self, project_id, request):
        state, context = self._editable(project_id, request["expected_revision"])
        output = self._current_output(state, request["output_id"])
        result = self._confirmed_result(state, context, request["result_id"])
        if result['data'].get('force_component'):
            from backend.application.report_authoring.force_adoption import write_selected
            return write_selected(self, project_id, {'expected_revision':state.revision,
                'expected_sha256':request['output_sha256'], 'result_ids':[result['result_id']]})
        if output['artifact']['sha256'] != request['output_sha256']:
            raise ReportAuthoringConflict('The report changed after selecting its result and appendix locations.')
        if (request.get('evidence_start') is not None or request.get('evidence_end') is not None) and not request.get('evidence_selection_confirmed'):
            raise ValueError('Review and explicitly confirm the selected old evidence blocks before replacement.')
        evidence = {key: request.get(key) for key in ('result_id', 'result_table', 'result_row', 'appendix_table', 'appendix_title', 'evidence_start', 'evidence_end')}
        if output['operation'] == 'result_update' and all(output.get('evidence', {}).get(key) == value for key, value in evidence.items()):
            return state
        def revalidate():
            current, current_context = self._editable(project_id, request['expected_revision'])
            if current_context != context:
                raise ReportAuthoringConflict('The project Matrix changed during the update.')
            self._confirmed_result(current, current_context, request['result_id'])
        return self._updated_copy(state, context, output, 'result_update', request['expected_revision'],
            lambda source, target: self.result_writer.update(source, target, result,
                result_table=request['result_table'], result_row=request['result_row'],
                appendix_table=request['appendix_table'], appendix_title=request['appendix_title'],
                evidence_start=request.get('evidence_start'), evidence_end=request.get('evidence_end')),
            revalidate, evidence)

    def _confirmed_result(self, state, context, result_id, *, include_peers=True, retired=None):
        if retired is None:
            retired = retest_evidence.retained_errors(self, state, context)
        if reason := retired.get(result_id):
            raise ReportAuthoringConflict(reason)
        return self._retained_result(state, context, result_id, include_peers=include_peers, retired=retired)

    def _confirmed_results(self, state, context, result_ids, *, include_peers=True):
        retired = retest_evidence.retained_errors(self, state, context)
        return [self._confirmed_result(state, context, key, include_peers=include_peers, retired=retired)
                for key in result_ids]

    def _retained_result(self, state, context, result_id, verified_source_ids=None, *, include_peers=True, retired=None):
        """Verify the original source independently of current adoption and delivery scope."""
        result = next((item for item in state.results if item['result_id'] == result_id), None)
        if result is None:
            raise LookupError('Confirmed result not found in this project.')
        if result['matrix_id'] != context['matrix_id']:
            raise ReportAuthoringConflict('The result refers to an older Matrix. Review its Group and Step again.')
        if result['kind'] in {'cr', 'resistance_stages'} and (issue := resistance_issue(context, result['target'], result['data'])):
            raise ReportAuthoringConflict(issue)
        if result['kind'] in {'mechanical', 'mechanical_qualitative'}:
            if result['target'] not in context['steps']:
                raise ReportAuthoringConflict('The mechanical result no longer matches this Matrix step.')
        if issue := force_issue(result['target'], result, retained=True):
            raise ReportAuthoringConflict(issue)
        source = self._source(state, result['source_id'])
        latest = next(item for item in reversed(state.sources) if self._source_family(item) == self._source_family(source))
        if latest.source_id != source.source_id:
            raise ReportAuthoringConflict('A newer source file was uploaded. Review and import its measurements again.')
        if verified_source_ids is None or source.source_id not in verified_source_ids:
            self.assets.read(state.project_id, source)
            if verified_source_ids is not None:
                verified_source_ids.add(source.source_id)
        if result['kind'] in {'external_reference', 'linked_temperature'} and not result['data'].get('adoption', {}).get('confirmed'):
            raise ReportAuthoringConflict('This source is retained, but its applicability to this project is still pending.')
        from backend.domain.electrical_workbook_blocks import component_key
        component = component_key(result)
        if (include_peers and verified_source_ids is None and force_direction(result)
                and len(force_directions(result['target']['test_item'])) > 1):
            result = self._force_with_applied_peers(state, context, result, retired)
        if component.startswith('llcr:'):
            key = tuple(result['target'][k] for k in ('group_id', 'row_id', 'step_token'))
            required = {component_key(peer) for peer in state.results if peer['matrix_id'] == context['matrix_id']
                        and tuple(peer['target'][k] for k in ('group_id', 'row_id', 'step_token')) == key
                        and component_key(peer).startswith('llcr:')}
            required.update(result['profile'].get('required_components', []))
            result = {**result, 'profile': {**result['profile'], 'required_components': sorted(required)}}
        if component or result.get('data', {}).get('force_component'):
            from backend.application.report_authoring.word_verdicts import editable_result
            return editable_result(state, result)
        return result

    def _force_with_applied_peers(self, state, context, result, retired):
        """Only a still-valid adopted peer may contribute to a new overall Word verdict."""
        from backend.application.report_authoring.force_adoption import current_differences
        # Retaining a manual Word value does not reconfirm the old measurement's grade.
        applied = set(self.active_result_ids(state)).difference(current_differences(state))
        outcomes = {}
        for peer in state.results:
            direction = force_direction(peer)
            if (not direction or peer['result_id'] not in applied or peer['target'] != result['target']
                    or direction == force_direction(result)):
                continue
            try:
                self._confirmed_result(state, context, peer['result_id'], include_peers=False, retired=retired)
            except (ValueError, LookupError, OSError):
                # The stale peer stays visible in coverage and cannot supply a verdict.
                continue
            outcomes[direction] = peer['outcome'] if direction not in outcomes else 'pending'
        return {**result, 'profile': {**result.get('profile', {}), 'applied_force_outcomes': outcomes}}

    def photo_slots(self, project_id, output_id, expected_revision):
        state, _ = self._editable(project_id, expected_revision)
        output = self._current_output(state, output_id)
        artifact = ReportSource(**output['artifact'])
        self.assets.read(project_id, artifact)
        return {'output_sha256': artifact.sha256, 'slots': self.photos.inspect(self.assets.path(project_id, artifact))}

    def photo_content(self, project_id, output_id, slot_id, *, thumbnail=False):
        state, _ = self.state(project_id)
        output = self._current_output(state, output_id)
        artifact = ReportSource(**output['artifact'])
        self.assets.read(project_id, artifact)
        path = self.assets.path(project_id, artifact)
        if thumbnail:
            return self.photos.read(path, slot_id, thumbnail=True)
        return self.photos.read(path, slot_id)

    def apply_photos(self, project_id, request):
        state, context = self._editable(project_id, request['expected_revision'])
        output = self._current_output(state, request['output_id'])
        if output['artifact']['sha256'] != request['output_sha256']:
            raise ReportAuthoringConflict('The report changed after selecting photo slots. Reload the slot preview.')
        replacements, evidence, selected = [], [], set()
        for assignment in request['assignments']:
            if assignment['slot_id'] in selected:
                raise ValueError('Assign each photo slot once.')
            selected.add(assignment['slot_id'])
            source = self._source(state, assignment['source_id'])
            if source.role != 'photo':
                raise ValueError('Choose a retained photo source for each slot.')
            replacements.append({'slot_id': assignment['slot_id'], 'content': self.assets.read(project_id, source),
                'crop_mode': assignment['crop_mode'], 'accept_slot_transform': assignment['accept_slot_transform']})
            evidence.append({**assignment, 'source_sha256': source.sha256})
        def revalidate():
            current, now = self._editable(project_id, request['expected_revision'])
            if now != context:
                raise ReportAuthoringConflict('Project authority changed during photo replacement.')
            for assignment in request['assignments']:
                self.assets.read(project_id, self._source(current, assignment['source_id']))
        return self._updated_copy(state, context, output, 'photo_replacement', request['expected_revision'],
            lambda source, target: self.photos.update(source, target, replacements), revalidate, {'assignments': evidence})

    def _customer_source(self, project_id, request):
        from .internal_state import uses_report_content

        state, context = self._editable(project_id, request['expected_revision'], saved_content_only=True)
        if (state.live or {}).get('preparing'):
            raise ReportAuthoringConflict('Create the project report before generating a customer report.')
        output = self._current_output(state, request['output_id'])
        artifact = ReportSource(**output['artifact'])
        if artifact.sha256 != request['output_sha256']:
            raise ReportAuthoringConflict('The reviewed Internal Report copy changed. Reload before customer conversion.')
        if self.live:
            self.live.require_migrated_content(state)
        if not uses_report_content(state):
            self.assets.read(project_id, artifact)
        return state, context, output, artifact

    def _customer_layout(self, state, artifact):
        from .internal_state import uses_report_content

        if not uses_report_content(state):
            return self.assets.path(state.project_id, artifact), artifact.sha256, None
        stored = state.live['document_content']
        if stored['source_id'] != artifact.source_id or stored['source_sha256'] != artifact.sha256:
            raise ReportAuthoringConflict('The saved report content changed. Reload before customer conversion.')
        template = self.assets.approved_template()
        basis = {}
        project_current = state.live.get('current_workspace')
        matrix = None if project_current else self.project_context(state.project_id).get('matrix_id')
        if matrix:
            from .current_projection import result_identity

            basis['result_stamp'] = result_identity(self, state)
            drafts = self.worksheet().store.rows(state.project_id, matrix)
            project_current = any(row.get('historical_version') or row.get('execution_details') for row in drafts)
        if project_current:
            from contextlib import nullcontext
            from .current_projection import OutputView

            # The saved layout alone lacks the latest Matrix and Chapter 6. A review
            # copy can use their current projection, but it grants no release receipt.
            view = OutputView(lambda: nullcontext(self.preparation), None)
            content, info = view.render(state.project_id, state.revision)
            if info['working_copy']:
                raise ReportAuthoringConflict('Check the outstanding Chapter 6 results before generating a customer report. '
                                              'You can still preview or generate a working copy.')
            basis.update(input_id=info['input_id'], result_stamp=info['result_stamp'])
        else:
            content = self.assets.compose_report(stored, template_bytes=template)
            if matrix:
                from .current_projection import check_retained_measurements

                # A verified measurement can supersede an intact signed row without editing the saved layout.
                check_retained_measurements(self, state.project_id, matrix, content, drafts)
        checksum = sha256(content).hexdigest()
        # Staging caches by source checksum. Never reuse the unprojected layout's path.
        candidate = replace(artifact, sha256=checksum, size_bytes=len(content))
        source = self.assets.stage_report(state.project_id, candidate, content)
        basis.update(content_sha256=checksum, internal_template_sha256=sha256(template).hexdigest(),
                     customer_template_sha256=self.customer.template_digest())
        if sha256(source.read_bytes()).hexdigest() != checksum:
            raise ReportAuthoringConflict('The approved report layout changed during preparation.')
        return source, checksum, basis

    def inspect_customer(self, project_id, request):
        state, context, _, artifact = self._customer_source(project_id, request)
        source, source_sha256, basis = self._customer_layout(state, artifact)
        temperatures = self._customer_results(state, context, source, request['temperature_result_ids'], reviewed=True)
        select_samples = request.get('select_samples', False)
        review = self.customer.inspect_content(source, temperatures, select_samples=select_samples)
        if review['source_sha256'] != source_sha256:
            raise ReportAuthoringConflict('The internal report changed during inspection. Reload it before continuing.')
        choices = next((item['customer_decisions'] for item in reversed(state.customer_outputs)
                        if item.get('review_source_sha256') == artifact.sha256
                        and (basis is None or item.get('review_layout_sha256') == source_sha256)), {})
        if select_samples:
            defaults = {field['id']: 'keep' for field in review['fields'] if field['kind'] == 'sample'}
            choices = {**defaults, **choices}
        if select_samples or basis is not None:
            review['customer_destination'] = self.delivery.customer_destination(state, basis) if state.live is not None else None
        return {**review, 'decisions': choices}

    def _customer_results(self, state, context, source, selected_ids, *, reviewed):
        applied = set(self.active_result_ids(state, include_retained_regions=True))
        if reviewed:
            selected_ids = list(dict.fromkeys([*selected_ids, *(result['result_id'] for result in state.results
                if result['kind'] == 'temperature' and result['result_id'] in applied)]))
        # Disclosure belongs to the retained region, even when a replacement
        # body or retest has withdrawn its credit as current evidence.
        regions = [item for item in state.results
                   if item['kind'] in {'external_reference', 'linked_temperature'}
                   and (item['result_id'] in applied or item['result_id'] in selected_ids)]
        if any(not item['data']['adoption'].get('customer_reference_allowed') for item in regions):
            raise ValueError('Confirm customer disclosure permission for each adopted related-report region before conversion.')
        retired = retest_evidence.retained_errors(self, state, context) if selected_ids or regions else {}
        temperatures = [self._confirmed_result(state, context, key, retired=retired) for key in selected_ids]
        if any(item['kind'] not in {'temperature', 'linked_temperature'} for item in temperatures):
            raise ValueError('Choose temperature results for the complete customer measurement supplement.')
        # Adopted native regions are already reviewed evidence, not a request to
        # recalculate them through the temperature Tools adapter.
        for retained in regions:
            if retained['result_id'] not in selected_ids:
                temperatures.append(self._confirmed_result(state, context, retained['result_id'], retired=retired))
        if any(result['result_id'] not in applied for result in temperatures):
            raise ValueError('Apply each selected temperature result to the current Internal Report copy first.')
        if any(result['kind'] == 'temperature' and result['result_id'] in applied and result['result_id'] not in selected_ids for result in state.results):
            raise ValueError('Include all temperature results applied to this Internal Report; a customer copy must not omit their measurement tables or curves.')
        for result in temperatures:
            if self.result_writer.inspect(source, result)['unreconciled_temperature_evidence']:
                raise ValueError('Old temperature evidence remains in the result Group. Explicitly replace its complete table, curve and conclusion before customer conversion.')
        return temperatures

    def generate_customer(self, project_id, request):
        published = self.repository.get(project_id)
        if (published.live or {}).get('document_content'):
            replayed = self.delivery.replay_customer(published, request)
            if replayed is not None:
                return replayed
        state, context, output, artifact = self._customer_source(project_id, request)
        from backend.application.report_authoring.chapters import conclusion_status
        from .internal_state import uses_report_content

        external_word = uses_report_content(state)
        if external_word:
            recovered = self.delivery.recover_customer(state, request)
            if recovered is not None:
                return recovered

        def project_facts(authority):
            information = self.read_information(project_id, authority) if self.read_information else None
            return (self.delivery._facts_stamp(state, authority), information.signature if information else None)

        reviewed_facts = project_facts(context) if external_word else None
        source_path, conversion_sha256, basis = self._customer_layout(state, artifact)

        def check_chapter(current, authority):
            chapter = conclusion_status(self, current, authority, output)
            if chapter.get('conflict'):
                raise ReportAuthoringConflict('Chapter 2 conflicts with the current evidence. ' + chapter['conflict'])
            if chapter['status'] == 'stale':
                raise ReportAuthoringConflict('Recheck Chapter 2 against the current evidence before creating the customer Word copy.')
            if chapter.get('unfilled_fields'):
                raise ReportAuthoringConflict('Complete the Chapter 2 fields before customer conversion: ' + ', '.join(chapter['unfilled_fields']))

        check_chapter(state, context)
        decisions = request.get('customer_decisions')
        select_samples = request.get('select_samples', False)
        if request.get('archive_previous') is False and (
            state.live is None or not select_samples or not request.get('replace_customer_sha256')
            or not request.get('customer_destination_token')
        ):
            raise ReportAuthoringConflict('Confirm direct overwrite for an existing project customer report.')
        if select_samples:
            if decisions is None:
                raise ValueError('Confirm the customer report contents before saving.')
        if state.live is not None and (select_samples or external_word):
            self.delivery.check_customer_destination(state, request, basis)
        temperatures = self._customer_results(state, context, source_path, request['temperature_result_ids'],
                                             reviewed=decisions is not None)

        def check_templates():
            if (sha256(self.assets.approved_template()).hexdigest() != basis['internal_template_sha256']
                    or self.customer.template_digest() != basis['customer_template_sha256']):
                raise ReportAuthoringConflict('An approved report template changed. Review customer contents again.')

        def check_evidence(current, authority):
            check_chapter(current, authority)
            if temperatures:
                self._confirmed_results(current, authority, (r['result_id'] for r in temperatures))

        def verify_publication():
            from .current_projection import result_identity
            from backend.shared.office_trace import event

            # The report revision is reserved here. Other evidence streams can
            # change independently, so read them against the captured report state.
            authority = self.project_context(project_id)
            if (authority != context or project_facts(authority) != reviewed_facts
                    or 'result_stamp' in basis and result_identity(self, state) != basis['result_stamp']):
                event('report_output_generation', channel='report_generation', operation='customer_output',
                      operation_id=customer.source_id, stage='customer_publication_authority', status='failed',
                      reason='project_evidence_changed')
                raise ReportAuthoringConflict('Project evidence changed during customer conversion. Review it again.')
            check_templates()
            check_evidence(state, authority)

        def revalidate():
            current, now = self._editable(project_id, request['expected_revision'], saved_content_only=True)
            if now != context:
                raise ReportAuthoringConflict('Project authority changed during customer conversion.')
            if basis is None:
                self.assets.read(project_id, artifact)
            else:
                check_templates()
            check_evidence(current, now)
        def write_copy(source, target):
            if external_word:
                template = self.assets.approved_template()
                if sha256(template).hexdigest() != basis['internal_template_sha256']:
                    raise ReportAuthoringConflict('The approved internal layout changed. Review customer contents again.')
                return self.customer.generate_reviewed(source, target, temperatures, decisions or {}, conversion_sha256,
                    select_samples=select_samples, template_sha256=basis['customer_template_sha256'],
                    internal_template=template)
            if decisions is None:
                return self.customer.generate(source, target, temperatures)
            return self.customer.generate_reviewed(source, target, temperatures, decisions, artifact.sha256,
                                                   select_samples=select_samples)

        if external_word:
            generated = self.assets.prepare_report_candidate(source_path, write_copy, revalidate)
        else:
            generated = self.drafts.update(project_id, context['dl_number'], source_path,
                write_copy, revalidate, matrix_id=context['matrix_id'], make_current=False)
        content = generated.file_path.read_bytes()
        customer = ReportSource(uuid4().hex, 'customer_copy', f"{context['dl_number']}-CR-review.docx",
            sha256(content).hexdigest(), len(content), self._now(), context['dl_number'])
        if not external_word:
            self.assets.retain(project_id, customer, content)
        record = {'output_id': customer.source_id, 'artifact': asdict(customer), 'base_source_id': state.base_source_id,
            'parent_output_id': output['output_id'], 'operation': 'customer_projection', 'status': 'needs_review',
            'issues': ['Customer review copy only. Not formally released.'], 'temperature_result_ids': [item['result_id'] for item in temperatures]}
        if external_word:
            record.update(external_word=True, review_layout_sha256=conversion_sha256)
            if 'result_stamp' in basis:
                record['result_stamp'] = basis['result_stamp']
        if decisions is not None:
            record.update(review_source_sha256=artifact.sha256, customer_decisions=decisions,
                          review_notices=self.customer.review_notices(generated.file_path))
        if state.live is not None:
            return self.delivery.retain_customer(state, record, content, request, basis=basis,
                                                 revalidate=verify_publication if external_word else None)
        return save_metadata(self, replace(state, customer_outputs=(*state.customer_outputs, record)), request['expected_revision'])

    def customer_check(self, project_id, request):
        state, context = self._editable(project_id, request['expected_revision'], saved_content_only=True)
        output = next((item for item in state.customer_outputs if item['output_id'] == request['output_id']), None)
        if output is None:
            raise LookupError('Customer review copy not found.')
        artifact = ReportSource(**output['artifact'])
        if artifact.sha256 != request['output_sha256']:
            raise ReportAuthoringConflict('Customer copy bytes changed. Inspect the current copy again.')
        if self.live and state.live is not None:
            self.delivery.current_customer_path(state, output)
        content = self.assets.read(project_id, artifact)
        target = (self.assets.stage_report(project_id, artifact, content) if output.get('external_word')
                  else self.assets.path(project_id, artifact))
        base = self._source(state, output['base_source_id'])
        forbidden = [base.report_dl] if base.report_dl and base.report_dl != context['dl_number'] else []
        forbidden += request['forbidden_project_ids']
        retired = retest_evidence.retained_errors(self, state, context) if state.results else {}
        scoped_references = [self._confirmed_result(state, context, key, retired=retired) for key in self.active_result_ids(state, include_retained_regions=True)
            if next(item for item in state.results if item['result_id'] == key)['kind'] in {'external_reference', 'linked_temperature'}]
        audit = self.customer.audit(target, sensitive_terms=request['sensitive_terms'],
            forbidden_project_ids=forbidden, reviewed_parts=request['reviewed_parts'], expected_project_dl=context['dl_number'],
            **({'scoped_references': scoped_references} if scoped_references else {}))
        issues = list(audit['issues'])
        if not request['disclosure_scope_confirmed']:
            issues.append({'code': 'disclosure_scope_unconfirmed', 'location': 'review', 'message':
                'Confirm the sensitive material/disclosure terms and check unclassified material before accepting the package check.', 'sha256': None})
        current = state.outputs[-1] if state.outputs else None
        if current is None or current['output_id'] != output['parent_output_id']:
            issues.append({'code': 'stale_customer_copy', 'location': 'review', 'message': 'A newer Internal Report copy exists. Regenerate the customer review copy.', 'sha256': None})
        if any(mapping.status == 'pending' for mapping in state.mappings):
            issues.append({'code': 'pending_decisions', 'location': 'review', 'message': 'Report source/mapping decisions remain pending or were invalidated. Resolve them before delivery.', 'sha256': None})
        if not current or request.get('content_review_sha256') != current['artifact']['sha256']:
            issues.append({'code': 'content_review_required', 'location': 'review', 'message': 'Review the exact Internal Report facts, specification, conclusions, photos and completeness; prior-project statements are not current evidence.', 'sha256': None})
        for key in self.active_result_ids(state, include_retained_regions=True):
            try:
                result = self._confirmed_result(state, context, key, retired=retired)
                if result['outcome'] == 'pending' or (result['kind'] == 'temperature' and not result['data'].get('sample_ids')):
                    issues.append({'code': 'pending_result_decision', 'location': key, 'message': 'Applied result acceptance or sample identities still need confirmation.', 'sha256': None})
                if result['kind'] == 'temperature' and current and not output.get('external_word'):
                    internal = ReportSource(**current['artifact'])
                    self.assets.read(project_id, internal)
                    if self.result_writer.inspect(self.assets.path(project_id, internal), result)['unreconciled_temperature_evidence']:
                        issues.append({'code': 'old_temperature_evidence', 'location': key, 'message': 'Old temperature table, curve or conclusion remains in this Group. Replace the explicit evidence region; content-review approval cannot bypass this check.', 'sha256': None})
            except (ValueError, LookupError):
                issues.append({'code': 'stale_result', 'location': key, 'message': 'An applied result no longer matches the retained source or current Matrix.', 'sha256': None})
        from .worksheet_coverage import checks, stamp
        worksheet_stamp = stamp(self, state, context)
        coverage = self.working_coverage(state, context) if worksheet_stamp else None
        if coverage:
            issues.extend(dict(item, sha256=None) for item in checks(coverage))
        if current:
            from .chapters import conclusion_status
            from .internal_content import chapters
            if (state.live or {}).get('document_content'):
                matches = [chapter for chapter in chapters(state)[0] if chapter['number'] == 2]
                if len(matches) > 1:
                    status = dict(status='stale', conflict='Multiple Conclusions sections require review.')
                else:
                    status = conclusion_status(self, state, context, current, next(iter(matches), None),
                                               coverage=coverage, chapter_resolved=True)
            else:
                status = conclusion_status(self, state, context, current, coverage=coverage)
            if status.get('conflict') or status['status'] == 'stale':
                issues.append(dict(code='conclusion_conflict', location='Chapter 2', sha256=None,
                                   message=status.get('conflict') or 'Review the updated conclusion evidence.'))
        llcr_context = self._llcr_review_context(state, context)
        if llcr_context:
            if (not llcr_context['applied_sha256'] or llcr_context['applied_dataset_id'] != llcr_context['current_dataset_id']
                    or llcr_context['applied_sha256'] != llcr_context['current_sha256']
                    or llcr_context.get('recorded_sha256') not in {None, llcr_context['applied_sha256']}):
                issues.append({'code': 'stale_llcr_result', 'location': 'llcr', 'message':
                    'Applied LLCR no longer matches the current confirmed dataset and Matrix. Review and update the Internal Report before checking this customer copy.', 'sha256': None})
            if llcr_context['pending']:
                issues.append({'code': 'pending_llcr_decision', 'location': 'llcr', 'message':
                    'Applied LLCR engineering acceptance remains not determined. Resolve its decision before delivery.', 'sha256': None})
        audit.update(passed=not issues, issues=issues, output_sha256=artifact.sha256,
            checked_at=self._now(), checked_by=request['reviewed_by'],
            sensitive_terms=request['sensitive_terms'], forbidden_project_ids=forbidden,
            reviewed_parts=request['reviewed_parts'], disclosure_scope_confirmed=request['disclosure_scope_confirmed'])
        audit['content_review_sha256'] = request.get('content_review_sha256')
        audit['review_context_sha256'] = self._review_context_sha256(state, context, llcr_context, worksheet_stamp)
        record = {**output, 'audit': audit, 'status': 'package_checked' if audit['passed'] else 'needs_review'}
        record.pop('recorded_audit', None)
        updated = replace(state, customer_outputs=tuple(record if item['output_id'] == output['output_id'] else item
                                                        for item in state.customer_outputs))
        if output.get('external_word'):
            def verify():
                self.live.require_unlocked(state)
                self.delivery.current_customer_path(state, output)
                self.assets.read(project_id, artifact)

            return self.repository.save_with_file(updated, request['expected_revision'], verify)
        return save_metadata(self, updated, request['expected_revision'])

    def customer_part(self, project_id, output_id, part_name):
        state, _ = self.state(project_id)
        output = next((item for item in state.customer_outputs if item['output_id'] == output_id), None)
        if output is None:
            raise LookupError('Customer review copy not found.')
        artifact = ReportSource(**output['artifact'])
        content = self.assets.read(project_id, artifact)
        target = (self.assets.stage_report(project_id, artifact, content) if output.get('external_word')
                  else self.assets.path(project_id, artifact))
        return self.customer.part(target, part_name)

    @classmethod
    def active_result_ids(cls, state, *, include_retained_regions=False):
        active, _ = cls._result_adoptions(state, include_retained_regions=include_retained_regions)
        return active

    @staticmethod
    def _result_adoptions(state, *, include_retained_regions=False, track_history=False):
        """Cell replacement retires grade authority but leaves separate disclosure regions in Word."""
        from backend.application.report_authoring.delivery_scope import step_key
        from backend.application.report_authoring.matrix_evidence import invalidated_results
        from backend.domain.electrical_workbook_blocks import component_key

        def assignment(result):
            component = result.get('data', {}).get('force_component') or component_key(result)
            return (*step_key(result['target']), component)

        results = {item['result_id']: item for item in state.results}
        active = {}
        history = set()
        withdrawn = {}
        for output in state.outputs:
            operation = output['operation']
            evidence = output.get('evidence', {})
            if text := evidence.get('worksheet_body'):
                replaced = {(r['group_id'], r['row_id'], r['step_token']) for r in text}
                active = {k: v for k, v in active.items() if k[:3] not in replaced or (
                    include_retained_regions and results[v]['kind'] in {
                        'external_reference', 'linked_temperature', 'temperature'})}
            if 'current_result_ids' in evidence:
                ids = list(evidence['current_result_ids'])
                if include_retained_regions:
                    ids.extend(evidence.get('disclosure_only_ids', ()))
                if track_history:
                    history.update(evidence.get('withdrawn_result_ids', ()))
            elif operation == 'prepare_base':
                active.clear()
                rows = [*evidence.get('force_reconciliation', []), *evidence.get('electrical_reconciliation', [])]
                ids = [row['result_id'] for row in rows
                       if row['matches'] or row.get('resolution') == 'keep_word']
            elif operation == 'project_information' or 'matrix_invalidated_steps' in evidence:
                retired = invalidated_results(state.results, evidence)
                if track_history and operation == 'external_edit':
                    withdrawn.update({key: output['artifact']['created_at']
                                      for key, value in active.items() if value in retired})
                active = {key: value for key, value in active.items() if value not in retired}
                continue
            elif operation in {'batch_assembly', 'force_update'}:
                ids = evidence.get('result_ids', [])
            elif operation == 'result_update':
                ids = [evidence['result_id']]
            else:
                continue
            for result_id in ids:
                result = results.get(result_id)
                if result is None:
                    continue
                key = assignment(result)
                step, component = key[:3], key[3]
                if not component:
                    active = {key:value for key,value in active.items() if key[:3] != step}
                else:
                    active.pop((*step, ''), None)
                active[key] = result_id
                if track_history:
                    history.add(result_id)
        # A competing candidate that predates the external edit is not a new
        # confirmation. Keep unrelated components independent.
        if withdrawn:
            for result in results.values():
                if (at := withdrawn.get(assignment(result))) and result.get('confirmed_at', '') <= at:
                    history.add(result['result_id'])
        return list(active.values()), history

    @classmethod
    def _review_context_sha256(cls, state, context, llcr_context=None, worksheet_stamp=''):
        active_ids = set(cls.active_result_ids(state, include_retained_regions=True))
        results = [item for item in state.results if item['result_id'] in active_ids]
        used_sources = {item.source_id for item in state.mappings} | {item['source_id'] for item in results}
        ancestors = []
        by_id = {item['output_id']: item for item in state.outputs}
        current = state.outputs[-1] if state.outputs else None
        while current and current not in ancestors:
            ancestors.append(current)
            used_sources.update(item['source_id'] for item in current.get('region_decisions', []))
            if current['operation'] == 'prepare_base':
                break
            current = by_id.get(current.get('parent_output_id'))
        used_sources.update(photo_dependencies(ancestors))
        frozen_layout = (state.base_source_id not in used_sources and ancestors
                         and ancestors[-1].get('evidence', {}).get('project_information', {}).get('mode') == 'similar')
        if state.base_source_id:
            used_sources.add(state.base_source_id)
        latest = {}
        for source in state.sources:
            latest[cls._source_family(source)] = source.source_id
        dependencies = [{"source_id": source.source_id, 'sha256': source.sha256,
                         'latest_source_id': (source.source_id if frozen_layout and source.source_id == state.base_source_id
                                              else latest[cls._source_family(source)])}
            for source in state.sources if source.source_id in used_sources]
        facts = {'matrix_id': context['matrix_id'], 'base_source_id': state.base_source_id,
            'internal_sha256': state.outputs[-1]['artifact']['sha256'] if state.outputs else None,
            'working_output_id': state.outputs[-1]['output_id'] if state.outputs else None,
            'mappings': [asdict(item) for item in state.mappings], 'result_ids': sorted(active_ids), 'sources': dependencies}
        facts['report_evidence'] = [{'output_id': item['output_id'], 'evidence': item.get('evidence'),
            'region_decisions': item.get('region_decisions', [])}
            for item in ancestors]
        if worksheet_stamp:
            facts['worksheet'] = worksheet_stamp
        if llcr_context is not None:
            facts['llcr'] = llcr_context
        return sha256(json.dumps(facts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def _llcr_review_context(self, state, context):
        from backend.application.report_authoring.llcr_projection import applied_dataset_evidence

        evidence = applied_dataset_evidence(state.outputs)
        if not evidence:
            return None
        if self.sections is None:
            return {'applied_dataset_id': evidence['dataset_id'], 'applied_sha256': None,
                    'current_dataset_id': None, 'current_sha256': None, 'pending': True}
        return {**self.sections.llcr_review_context(state.project_id, evidence['dataset_id'], context['matrix_id']),
                'recorded_sha256': evidence['sha256']}

    def check_photo_slots(self, path, evidence):
        if not evidence.get('assignments'):
            return
        selected_slots = {item['slot_id'] for item in evidence['assignments']}
        slots = self.photos.inspect(path)
        evidence['applied_photo_slots'] = [slot for slot in slots if slot['slot_id'] in selected_slots]
        if 'result_group' in evidence:
            from .group_photos import check_media
            check_media(slots, evidence['result_group']['slot_ids'], selected_slots)
        if len(evidence['applied_photo_slots']) != len(evidence['assignments']):
            raise ValueError('The saved Word photo positions changed. Reload the chapter and review the images.')

    def _updated_copy(self, state, context, output, operation, expected_revision, generate, revalidate, evidence, *,
                      issues=None, before_commit=None):
        from .internal_state import uses_report_content

        if self.live:
            self.live.require_migrated_content(state)
        artifact = ReportSource(**output["artifact"])
        self.assets.read(state.project_id, artifact)
        changed = [None]
        def generate_copy(source, target):
            changed[0] = generate(source, target)
        def validate_retained_source():
            self.assets.read(state.project_id, artifact)
            current, now = self._editable(state.project_id, expected_revision)
            if now != context:
                raise ReportAuthoringConflict('Project authority changed while updating the report copy.')
            self._current_output(current, output['output_id'])
            revalidate()
        source = self.assets.path(state.project_id, artifact)
        if uses_report_content(state):
            result = self.assets.prepare_report_candidate(source, generate_copy, validate_retained_source)
        else:
            result = self.drafts.update(state.project_id, context["dl_number"], source,
                generate_copy, validate_retained_source, matrix_id=context["matrix_id"], make_current=False)
        content = result.file_path.read_bytes()
        unchanged = changed[0] is False or sha256(content).hexdigest() == artifact.sha256
        if moved := evidence.get('paragraph_remap'):
            from .sample_photos import relocate_mapping
            state = replace(state, mappings=tuple(relocate_mapping(m, moved) for m in state.mappings))
        self.check_photo_slots(result.file_path, evidence)
        # Selecting equipment or a new LLCR authority is durable even if its
        # rendered rows are identical. Repeated identical decisions add no version.
        new_selection = (bool(evidence.get('table_wording')) or 'sample_links' in evidence or 'sample_grid' in evidence or
                         bool(evidence.get('wording') and evidence.get('target_blocks')))
        if operation == 'equipment_update':
            previous = output
            if 'report_ids' in evidence:
                previous = next((item for item in self._equipment_ancestors(state, output)
                                 if item['operation'] == operation), None)
            new_selection = previous is None or previous['operation'] != operation or previous.get('evidence') != evidence
        if operation == 'llcr_update':
            from backend.application.report_authoring.llcr_projection import applied_dataset_evidence
            previous = applied_dataset_evidence(state.outputs)
            new_selection = (previous is None or previous['dataset_id'] != evidence['dataset_revision_id']
                or previous['sha256'] not in {None, evidence['llcr_dataset_sha256']})
        if unchanged and not new_selection:
            if evidence.get('assignments'):
                ancestors = list(self.document_review._ancestors(state, output))
                # Identical pixels can have a new evidence source or confirm a changed caption.
                if active_photos(ancestors) == active_photos([{'evidence': evidence}, *ancestors]):
                    return state
            elif operation == 'project_information':
                from .project_information import last_sync
                if last_sync(state).get('signature') == evidence['project_information']['signature']:
                    return state
            else:
                return state
        updated = ReportSource(result.report_revision_id, "working_copy", result.file_name,
            sha256(content).hexdigest(), len(content), self._now(), context["dl_number"])
        if uses_report_content(state):
            self.assets.stage_report(state.project_id, updated, content)
        else:
            self.assets.retain(state.project_id, updated, content)
        record = {"output_id": updated.source_id, "artifact": asdict(updated), "base_source_id": state.base_source_id,
            "parent_output_id": output["output_id"], "status": "needs_review",
            "issues": output["issues"] if issues is None else issues,
            "operation": operation, "evidence": evidence}
        if operation == 'result_update' and isinstance(changed[0], dict) and changed[0].get('pagination_groups'):
            record['evidence'] = {**evidence, **changed[0]}
            record['issues'] = [*output['issues'], 'Pagination protection keeps identified Group headings, result-table headers and first rows together; their pagination properties may change, not their text, font or images.']
        from backend.application.report_authoring.word_verdicts import record_written
        record_written(self, state, record, self.assets.path(state.project_id, updated))
        from .wording_workflow import refresh_after_evidence
        pending = refresh_after_evidence(self, replace(state, outputs=(*state.outputs, record)), context)
        return self._commit_internal(pending, expected_revision, before_commit=before_commit)

    @staticmethod
    def _current_output(state, output_id):
        if not state.outputs or state.outputs[-1]["output_id"] != output_id:
            raise ReportAuthoringConflict("Choose the current working copy; a newer report edit may exist.")
        return state.outputs[-1]

    @staticmethod
    def _source(state, source_id):
        source = next((item for item in state.sources if item.source_id == source_id), None)
        if source is None:
            raise LookupError("Report source not found in this project.")
        return source

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat()
