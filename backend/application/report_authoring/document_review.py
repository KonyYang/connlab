"""Coverage and rendering evidence for the selected working copy, never release authority."""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import re
from uuid import uuid4

from .submission import save_metadata
from backend.application.report_authoring.assembly import digest
from backend.application.report_authoring.photo_plan import photo_candidates
from backend.application.report_authoring.photo_evidence import active_photos
from backend.domain.report_authoring import ReportAuthoringConflict, ReportSource


def _region_history(ancestry):
    decisions, applied = {}, {}
    for output in reversed(ancestry):
        evidence = output.get('evidence', {})
        moved = evidence.get('paragraph_remap', {})
        if moved:
            for records in (decisions, applied):
                previous = list(records.items())
                records.clear()
                for key, item in previous:
                    part, _, index = key.rpartition(':')
                    if part not in ('word/document.xml', 'group:word/document.xml') or index not in moved:
                        records[key] = item
                    elif moved[index] is not None and not part.startswith('group:'):
                        # Group hashes include absolute paragraph positions. Recheck
                        # moved groups, but keep individual decisions bound to their node.
                        new = f'{part}:{moved[index]}'
                        records[new] = {**item, 'region_id': new}
        decisions.update((item['region_id'], item) for item in output.get('region_decisions', []))
        applied.update((item['region_id'], item) for item in evidence.get('applied_regions', []))
        for owner, hashes in evidence.get('applied_region_index', {}).items():
            for fingerprint, locations in hashes.items():
                for location in locations:
                    applied[location] = dict(region_id=location, sha256=fingerprint, owned_result=owner)
    return decisions, applied


class ReportDocumentReview:
    def __init__(self, authoring, inspector, renderer):
        self.authoring, self.inspector, self.renderer = authoring, inspector, renderer

    def _source_current(self, state, source_id, expected_sha):
        try:
            source = self.authoring._source(state, source_id)
            latest = next(item for item in reversed(state.sources)
                          if self.authoring._source_family(item) == self.authoring._source_family(source))
            self.authoring.assets.read(state.project_id, source)
            return source.sha256 == expected_sha and latest.source_id == source_id
        except (LookupError, ValueError, OSError):
            return False

    @staticmethod
    def _ancestors(state, output):
        if (state.live or {}).get('current_workspace'):
            yield output
            return
        yield from ReportDocumentReview._retained_chain(state, output)

    @staticmethod
    def _retained_chain(state, output):
        outputs = {item['output_id']: item for item in state.outputs}
        seen = set()
        while output and output['output_id'] not in seen:
            seen.add(output['output_id'])
            yield output
            if output['operation'] == 'prepare_base':
                break
            output = outputs.get(output.get('parent_output_id'))

    def current(self, project_id, request):
        service = self.authoring
        state, context = service._editable(project_id, request['expected_revision'])
        customer = next((item for item in state.customer_outputs if item['output_id'] == request['output_id']), None)
        if customer:
            if not state.outputs or customer['parent_output_id'] != state.outputs[-1]['output_id']:
                raise ReportAuthoringConflict('The customer copy belongs to an older Internal Report. Regenerate it before review.')
            if customer['artifact']['sha256'] != request['output_sha256']:
                raise ReportAuthoringConflict('The selected customer copy changed.')
            service.assets.read(project_id, ReportSource(**customer['artifact']))
            return state, context, customer, {'complete': False, 'regions': [], 'numbering': {}, 'slots': []}
        output = service._current_output(state, request['output_id'])
        if output['artifact']['sha256'] != request.get('output_sha256', output['artifact']['sha256']):
            raise ReportAuthoringConflict('The selected report changed. Reload its working copy.')
        review = self.inspect(project_id, output['output_id'], state.revision)
        return state, context, output, review

    def inspect(self, project_id, output_id, expected_revision, *, coverage=None, conclusion=None):
        service = self.authoring
        state, context = service._editable(project_id, expected_revision)
        output = service._current_output(state, output_id)
        artifact = ReportSource(**output['artifact'])
        service.assets.read(project_id, artifact)
        path = service.assets.path(project_id, artifact)
        report = self.inspector.inspect(path)
        grouped = {}
        for region in report['regions']:
            grouped.setdefault(region['group_id'], []).append(region)
        group_hashes = {key: digest([{'id': item['region_id'], 'sha256': item['sha256']} for item in items]) for key, items in grouped.items()}
        base = service._source(state, output['base_source_id'])
        reference = base.role == 'layout_reference'
        applied = set(service.active_result_ids(state))
        results = [item for item in state.results if item['result_id'] in applied]
        valid_results = {}
        from .retest_evidence import retained_errors
        retired = retained_errors(service, state, context) if results else {}
        for result in results:
            try:
                valid_results[result['result_id']] = service._confirmed_result(state, context, result['result_id'], retired=retired)
            except (LookupError, ValueError, OSError):
                continue
        source_cache = {}
        sources = {item.source_id: item for item in state.sources}
        def source_current(source_id, expected_sha):
            key = (source_id, expected_sha)
            if source_id not in sources or sources[source_id].role == 'layout_reference':
                return False
            if key not in source_cache:
                source_cache[key] = self._source_current(state, source_id, expected_sha)
            return source_cache[key]
        ancestry = list(self._ancestors(state, output))
        decisions, applied_regions = _region_history(ancestry)
        from .worksheet_coverage import checks, stamp
        from .worksheet_adoption import _label
        findings = list(report['issues'])
        worksheet_stamp = stamp(service, state, context)
        verified_cells = set()
        if worksheet_stamp:
            coverage = coverage or service.working_coverage(state, context)
            findings.extend(checks(coverage))
            verified_cells = {(_label({'label': r['group_label']}), r['step_token']) for r in coverage['rows']
                       if any(k.startswith('worksheet:') for k in r['applied_result_ids'])}
        if conclusion is None:
            from .chapters import conclusion_status
            conclusion = conclusion_status(service, state, context, output, coverage=coverage)
        if conclusion.get('conflict'):
            findings.append(dict(code='conclusion_conflict', location='Chapter 2', message=conclusion['conflict']))
        for region in report['regions']:
            value = region['text']
            conflicts = []
            identities = set(re.findall(r'\bDL-\d{4}-\d{2}-\d{3}[A-Za-z0-9]*\b', value, re.I))
            recorded = applied_regions.get(region['region_id'])
            result_tag = region['owned_result'] or region.get('associated_result', '')
            region_result = next((item for key, item in valid_results.items()
                if result_tag == 'connlab-report-result:' + key and recorded and recorded['sha256'] == region['sha256']), None)
            adopted = (region_result or {}).get('data', {}).get('adoption', {})
            allowed_ids = {context['dl_number'].upper()}
            if adopted.get('confirmed') and region_result['kind'] in {'external_reference', 'linked_temperature'}:
                allowed_ids.update(value.upper() for value in re.findall(r'\bDL-\d{4}-\d{2}-\d{3}[A-Za-z0-9]*\b', adopted.get('report_identity', ''), re.I))
            if {value.upper() for value in identities} - allowed_ids:
                conflicts.append('Old project identity remains outside a scoped adopted result.')
            targeted_mappings = [item for item in state.mappings if item.status == 'confirmed' and item.report_target
                        and (not item.matrix_id or item.matrix_id == context['matrix_id'])
                        and (item.report_target['part'], item.report_target['paragraph']) ==
                        (region['target']['part'], region['target']['paragraph'])]
            mappings = [item for item in targeted_mappings if item.source_id in sources and source_current(item.source_id, sources[item.source_id].sha256)]
            for mapping in mappings:
                if mapping.value not in value:
                    conflicts.append(f'Confirmed {mapping.fact_role} value is not present at the recorded location: {mapping.value}. If content moved, reselect its target and confirm the mapping; this check does not establish that the business value is wrong.')
                if region['kind'] in {'revision_date', 'authorization_date'} and mapping.fact_role != region['kind']:
                    conflicts.append('Revision date and authorization date refer to different facts.')
            for result in valid_results.values():
                if result_tag != 'connlab-report-result:' + result['result_id'] or not region.get('semantic_heading'):
                    continue
                data = result.get('data', {})
                if result['kind'] == 'mechanical':
                    kind = data.get('test_type', '')
                    if kind == 'retention' and re.search(r'\bmating\b', value, re.I):
                        conflicts.append('Mating heading is attached to confirmed retention evidence.')
                    colors = {str(row.get('color', '')).casefold() for row in data.get('rows', [])} - {''}
                    mentioned_colors = {color for color in colors if re.search(r'\b' + re.escape(color) + r'\b', value, re.I)}
                    if mentioned_colors and len(colors) > 1 and mentioned_colors != colors:
                        conflicts.append('A single-color heading does not describe all confirmed specimen colors.')
            decision = None
            for key, expected_hash in ((region['region_id'], region['sha256']),
                                       (region['group_id'], group_hashes[region['group_id']])):
                candidate = decisions.get(key)
                if not candidate or candidate['region_sha256'] != expected_hash or candidate.get('matrix_id') != context['matrix_id']:
                    continue
                try:
                    if source_current(candidate['source_id'], candidate['source_sha256']):
                        decision = candidate
                        break
                except (LookupError, ValueError, OSError):
                    continue
            owned = region_result is not None and region_result['outcome'] != 'pending'
            if region.pop('worksheet_cell', None) in verified_cells and not region['has_fields']:
                owned = True
            structural = value.strip() in {'E-3707', 'E-4515'} or bool(re.fullmatch(r'[\s*\-–—]*End of Report[\s*\-–—]*', value, re.I))
            whole_fact = any(value.strip() == mapping.value.strip() for mapping in mappings)
            status = 'conflict' if conflicts else ('verified' if whole_fact or owned or structural or decision else
                ('partially_verified' if mappings else ('needs_review' if reference else 'retained')))
            reasons = conflicts or (['Confirmed mappings prove only the listed facts, not the other wording, measurements or Pass in this region.'] if status == 'partially_verified' else
                (['Confirm this inherited region against current project evidence.'] if status == 'needs_review' else []))
            if len(mappings) != len(targeted_mappings):
                reasons.append('Supporting evidence is missing or superseded; its old confirmation is not reused.')
            region.update(status=status, reasons=reasons, decision=decision,
                          confirmed_facts=[{'fact_role': item.fact_role, 'value': item.value, 'source_id': item.source_id} for item in mappings])
            findings.extend({'code': 'semantic_conflict', 'message': message, 'location': region['region_id']} for message in conflicts)
        assigned = active_photos(ancestry)
        for slot in report['slots']:
            recorded = assigned.get(slot['slot_id'])
            valid = False
            if recorded:
                assignment, prior, matrix = recorded
                source = sources.get(assignment['source_id'])
                valid = (matrix in (None, context['matrix_id']) and bool(source) and prior == slot
                         and source_current(source.source_id, assignment.get('source_sha256', source.sha256)))
            slot['coverage'] = 'replaced' if valid else ('needs_review' if reference else 'retained')
            if reference and not valid:
                findings.append({'code': 'inherited_photo', 'message': 'An inherited photograph has not been replaced or scoped to this project.', 'location': slot['slot_id']})
        numbering = self.inspector.numbering(path)
        groups = []
        for key, items in grouped.items():
            statuses = {item['status'] for item in items}
            status = 'conflict' if 'conflict' in statuses else ('verified' if statuses == {'verified'} else 'needs_review')
            groups.append({'region_id': key, 'sha256': group_hashes[key], 'kind': items[0]['group_title'],
                'text': '\n'.join(item['text'] for item in items), 'status': status,
                'reasons': list(dict.fromkeys(reason for item in items for reason in item['reasons'])),
                'paragraph_count': len(items), 'region_ids': [item['region_id'] for item in items]})
        snapshot = {'output': artifact.sha256, 'sources': [asdict(item) for item in state.sources],
                    'mappings': [asdict(item) for item in state.mappings], 'results': list(state.results),
                    'active_results': sorted(applied), 'context': context, 'decisions': decisions}
        if worksheet_stamp:
            snapshot['worksheet'] = worksheet_stamp
        return {**report, 'output_id': output_id, 'output_sha256': artifact.sha256,
            'base_role': base.role, 'findings': findings, 'numbering': numbering,
            'photo_candidates': photo_candidates(state, report['slots']),
            'region_groups': groups,
            'review_sha256': digest(snapshot),
            'complete': not findings and all(item['status'] == 'verified' for item in report['regions'])
                and (coverage or service.coverage(project_id))['complete'],
            'notice': 'Structural checks do not confirm measurements, visual layout or formal release.'}

    def confirm_regions(self, project_id, request):
        service = self.authoring
        state, context, output, review = self.current(project_id, request)
        if output in state.customer_outputs:
            raise ValueError('Regional content decisions apply to the Internal Report, not its customer projection.')
        if review['review_sha256'] != request['review_sha256']:
            raise ReportAuthoringConflict('The report evidence changed. Inspect again before recording regional decisions.')
        regions = {item['region_id']: item for item in [*review['regions'], *review['region_groups']]}
        decisions = {item['region_id']: item for item in output.get('region_decisions', [])}
        for selected in request['decisions']:
            region = regions.get(selected['region_id'])
            if not region or region['sha256'] != selected['region_sha256']:
                raise ReportAuthoringConflict('A selected region changed.')
            if region['status'] == 'conflict':
                raise ValueError('Correct the conflicting report content; an acknowledgement cannot clear a detected error.')
            source = service._source(state, selected['source_id'])
            service.assets.read(project_id, source)
            if source.source_id == state.base_source_id or source.role == 'layout_reference':
                raise ValueError('Use current project evidence, not the historical layout itself, to adopt inherited content.')
            if not self._source_current(state, source.source_id, source.sha256):
                raise ValueError('Choose the latest retained evidence version for this regional decision.')
            decisions[region['region_id']] = {**selected, 'source_sha256': source.sha256, 'matrix_id': context['matrix_id'],
                'confirmed_by': request['confirmed_by'], 'confirmed_at': service._now()}
        return self._save_output(state, output, region_decisions=list(decisions.values()))

    def _save_output(self, state, output, **updates):
        collection = 'customer_outputs' if output in state.customer_outputs else 'outputs'
        entries = tuple({**entry, **updates} if entry['output_id'] == output['output_id'] else entry
                        for entry in getattr(state, collection))
        return save_metadata(self.authoring, replace(state, **{collection: entries}), state.revision)

    def render(self, project_id, request):
        service = self.authoring
        state, context, output, review = self.current(project_id, request)
        artifact = ReportSource(**output['artifact'])
        content = service.assets.read(project_id, artifact)
        document_sha256 = sha256(content).hexdigest()
        existing = output.get('visual_preview')
        if (existing and existing['output_sha256'] == artifact.sha256
                and existing.get('document_sha256', artifact.sha256) == document_sha256):
            service.assets.read(project_id, ReportSource(**existing['artifact']))
            return state
        if self.renderer is None:
            raise ValueError('Microsoft Word preview is not configured on this computer.')
        plan = output.get('evidence', {}).get('document_plan', {})
        anchors = [item['new'] for item in plan.get('facts', [])]
        anchors += [item['new'] for item in (plan.get('figure_numbering') or {}).get('replacements', [])]
        anchors += [item[key] for item in plan.get('results', []) for key in ('new_result', 'new_comment') if item.get(key)]
        selected_slots = {item['slot_id'] for item in output.get('evidence', {}).get('assignments', [])}
        anchors += [slot['caption'] for slot in review['slots'] if slot['slot_id'] in selected_slots and slot['caption']]
        review['changed_text_anchors'] = anchors
        rendered = self.renderer.render(content, review=review)
        current, now = service._editable(project_id, state.revision)
        if now != context or service.assets.read(project_id, artifact) != content:
            raise ReportAuthoringConflict('The report or project changed while Word was rendering. Reload before previewing.')
        pdf = ReportSource(uuid4().hex, 'visual_preview', Path(artifact.file_name).stem + '.pdf',
            sha256(rendered['content']).hexdigest(), len(rendered['content']), service._now(), context['dl_number'])
        service.assets.retain(project_id, pdf, rendered['content'])
        record = {key: value for key, value in rendered.items() if key != 'content'}
        record.update(artifact=asdict(pdf), output_sha256=artifact.sha256, created_at=service._now(),
                      status='rendered_not_reviewed', document_sha256=document_sha256)
        return self._save_output(current, output, visual_preview=record)

    def preview_content(self, project_id, output_id):
        service = self.authoring
        state, _ = service.state(project_id)
        output = next((item for item in (*state.outputs, *state.customer_outputs) if item['output_id'] == output_id), None)
        preview = output.get('visual_preview') if output else None
        if not preview or preview['output_sha256'] != output['artifact']['sha256']:
            raise LookupError('No Word preview is retained for this exact working version.')
        artifact = ReportSource(**preview['artifact'])
        return service.assets.read(project_id, artifact), artifact.file_name

    def review_pages(self, project_id, request):
        state, _, output, review = self.current(project_id, request)
        preview = output.get('visual_preview')
        if not preview or preview['artifact']['sha256'] != request['preview_sha256']:
            raise ReportAuthoringConflict('The Word preview changed; review this version again.')
        artifact = ReportSource(**output['artifact'])
        current = self.authoring.assets.read(project_id, artifact)
        if sha256(current).hexdigest() != preview.get('document_sha256', artifact.sha256):
            raise ReportAuthoringConflict('The current document or template changed. Render a fresh Word preview.')
        pages = sorted(set(request['pages']))
        if pages != list(range(1, preview['page_count'] + 1)):
            raise ValueError('Review every page of this exact Word preview; do not assume a fixed page count.')
        return self._save_output(state, output, visual_preview={**preview, 'status': 'visually_reviewed',
            'reviewed_pages': pages, 'reviewed_by': request['confirmed_by'], 'reviewed_at': self.authoring._now(),
            'notes': request['notes'], 'content_complete': review['complete']})
