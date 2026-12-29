"""One projection for report preparation, chapter suggestions and retained working copies."""
from dataclasses import asdict, replace
from hashlib import sha256
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.domain.report_authoring import ReportSource, ReportAuthoringConflict
from backend.infrastructure.files.report_wording import WordingLibrary
from backend.infrastructure.office.report_authoring.chapters import WordChapters, narrative_edits
from .conclusion_draft import DRAFT
from .conclusion_templates import drafts as conclusion_drafts
from .wording import choose, purpose_drafts, seed_templates
from .project_basis import purpose_basis
from .wording_scope import conclusion_options

AUTO = {'system', 'placeholder', 'blank'}
logger = logging.getLogger(__name__)


def templates(root, chapter):
    if not root or not (root / 'chapter-patterns.sqlite3').is_file():
        return seed_templates(chapter)
    return WordingLibrary(root).list(chapter)


def prepare_report(report, root=None, basis_review=''):
    if report.purpose_revision or report.purpose_text.strip() or report.reviewed_purpose is not None:
        return report
    facts = purpose_basis(report, basis_review=basis_review)
    match = choose(facts, templates(root, 1))
    if match.get('reason'):
        # Do not silently turn a conflict, retest or unresolved special basis
        # into a routine claim against the default product specification.
        from .purpose_wording import PENDING, UNRESOLVED_PURPOSE
        match['suggestion'] = UNRESOLVED_PURPOSE.replace('{{product}}', facts['values'].get('product', PENDING))
    return replace(report, suggested_wording=match.get('suggestion',''), wording_id=match.get('selected_id',''),
                   wording_reason=match.get('reason',''))


def attach_suggestion(info, root):
    if not info.basic_confirmed:
        return info
    report = prepare_report(info.report, root, info.basis_review)
    return replace(info, report=report)


def text_of(chapter):
    return '\n'.join(block['text'].replace('\n','\u2028') for block in chapter['blocks']
                     if block['kind']=='paragraph')


def first_origins(report, mode, selected):
    # Only the template initialization owns these values. An identical sentence
    # in a pre-existing report is not authorization to replace it.
    from .purpose_wording import generated_purpose
    text = generated_purpose(report)
    origin = 'manual' if report.purpose_text.strip() else 'cleared' if report.purpose_revision else 'system'
    if mode == 'similar' and 'reuse.purpose' in selected:
        return {'1': dict(origin='manual'), '2': dict(origin='placeholder', text=DRAFT)}
    return {'1':dict(origin=origin,text=text,template_id=report.wording_id,previous=''),
            '2':dict(origin='placeholder', text=DRAFT)}


def provenance(service, state, output, chapter):
    number = str(chapter['number'])
    current = text_of(chapter)
    for prior in service.document_review._ancestors(state,output):
        if delivered(state, prior):
            return {'origin': 'delivered'}
        ev = prior.get('evidence',{})
        if number=='2' and (prior.get('conclusion_review') or ev.get('conclusion_review')):
            return {'origin':'confirmed'}
        entry = ev.get('wording',{}).get(number)
        if entry:
            if entry['origin'] in AUTO and current != entry.get('text'):
                return {'origin':'manual'}
            return entry
        if ev.get('chapter')==int(number) and ev.get('target_blocks'):
            return {'origin':'manual' if current.strip() else 'cleared'}
        if prior['operation'] in {'external_edit','section_import'} and not ev.get('sample_information'):
            return {'origin':'manual'}
    return {'origin':'manual' if current.strip() else 'blank'}


def delivered(state, output):
    receipt = state.delivery or {}
    return receipt.get('status') == 'completed' and receipt.get('output_id') == output['output_id']


def protected_wording(service, state, output, number):
    # Historical reports without a trusted generator marker retain their wording.
    for prior in service.document_review._ancestors(state, output):
        if delivered(state, prior) or prior['operation'] == 'external_edit':
            return True
        evidence = prior.get('evidence', {})
        entry = evidence.get('wording', {}).get(str(number))
        if entry:
            return entry['origin'] not in AUTO
        if evidence.get('chapter') == number:
            return True
    return True


def purpose_conditions(chapters):
    """Only factual conditions flow back from a reviewed conclusion, never the verdict."""
    conclusions = [item for item in chapters if item['number'] == 2]
    if len(conclusions) != 1:
        return {}
    chapter = conclusions[0]
    wording = chapter.get('wording', {})
    current = chapter.get('review', {}).get('status') == 'current'
    if wording.get('reason'):
        return {}
    keys = {'ambient'}
    if current:
        keys.update({'preconditioning', 'airflow_limit', 'cutoff_date', 'change', 'retest_scope'})
    return {k: v for k, v in wording.get('values', {}).items() if k in keys}


def _draft_scope(service, state, context, coverage, draft):
    from .chapters import _snapshot
    from .wording_scope import selected_rows
    try:
        selected_rows(coverage, draft['scope'])
    except ValueError:
        return None, None, True
    try:
        stamp, _ = _snapshot(service, state, context, draft['scope'], draft['source_ids'], coverage=coverage)
    except (ValueError, OSError, LookupError):
        stamp = None
    if stamp != draft['fingerprint']:
        return draft['scope'], None, True
    return draft['scope'], draft.get('details') or None, False


def describe(service, state, context, output, chapter, info, *, scope=None, details=None, coverage=None,
             conditions=None):
    number = chapter['number']
    entry = provenance(service,state,output,chapter)
    options = templates(service.assets.root,number)
    if number == 1:
        facts = purpose_basis(info.report, basis_review=info.basis_review, extra=conditions)
        if not info.basic_confirmed:
            facts['reason'] = 'Confirm Basic Information before using project values.'
        result = choose(facts, options)
        purpose_drafts(result, confirmed=info.basic_confirmed, basis_review=info.basis_review)
    else:
        coverage = coverage or service.working_coverage(state,context)
        review = chapter.get('review') or {}
        stale = False
        if scope is None and review.get('status') == 'current':
            scope = review.get('scope') or None
            details = review.get('details') or None
        elif scope is None and entry.get('draft_scope'):
            scope, details, stale = _draft_scope(service, state, context, coverage, entry['draft_scope'])
        if stale:
            result = choose(dict(scenario='custom', values={}, scope=scope or [], draft_stale=True,
                reason='The project or evidence changed. Preview the scope and conditions again.'), options)
        else:
            result = conclusion_options(state, context, info, coverage, options, scope=scope, details=details)
            if details:
                result['details'] = details
        conclusion_drafts(result, confirmed=info.basic_confirmed, basis_review=info.basis_review)
        result['coverage'] = coverage
    result['origin'] = entry['origin']
    if entry.get('origin')=='system' and 'previous' in entry:
        result['previous'] = entry['previous']
    return result


def verify_auto_drafts(service, state, *, first):
    """Recheck generated statements at publication, including a stored preparation."""
    if not state.outputs or not service.read_information:
        return
    remaining = {'1', '2'}
    context = info = None
    for prior in service.document_review._ancestors(state, state.outputs[-1]):
        evidence = prior.get('evidence', {})
        if delivered(state, prior) or prior['operation'] == 'external_edit' or evidence.get('restored_output_id'):
            break
        if prior.get('conclusion_review') or evidence.get('conclusion_review'):
            remaining.discard('2')
        for number, entry in evidence.get('wording', {}).items():
            if number not in remaining:
                continue
            remaining.remove(number)
            if entry['origin'] != 'system' or not entry.get('template_id'):
                continue
            if context is None:
                context = service.project_context(state.project_id)
                info = service.read_information(state.project_id, context)
            options = templates(service.assets.root, int(number))
            if number == '1':
                current = choose(purpose_basis(info.report, basis_review=info.basis_review), options)
            else:
                coverage = service.working_coverage(state, context)
                current = conclusion_options(state, context, info, coverage, options)
            if not info.basic_confirmed or not any(
                    option['id'] == entry['template_id'] and option.get('rendered') == entry['text']
                    for option in current['templates']):
                chapter = 'Purpose' if number == '1' else 'Conclusions'
                raise ReportAuthoringConflict(
                    f'Project facts, evidence or wording changed. Review {chapter} before creating the report.')
        if not first or not remaining:
            break


def published_wording(service, state, *, first=False):
    """Count only what survived edits up to the actual publication, once per report."""
    if not state.outputs:
        return
    remaining = {'1', '2'}
    used = []
    for output in service.document_review._ancestors(state, state.outputs[-1]):
        if output['operation'] == 'external_edit':
            break
        for number, entry in output.get('evidence', {}).get('wording', {}).items():
            if number in remaining:
                remaining.remove(number)
                if entry.get('template_id') and entry.get('text', '').strip():
                    used.append(entry['template_id'])
        if not first or not remaining:
            break
    record_selection(service, state, used)


def record_selection(service, state, selections):
    if not selections:
        return
    # Counts are secondary to an already committed Word edit. A counter failure
    # must never cause a retry of the user's successful report save.
    import sqlite3
    root = getattr(service.assets,'root',None)
    if not root:
        return
    for item_id in set(selections):
        try:
            key = (state.live or {}).get('dl_number') or state.base_source_id or state.project_id
            WordingLibrary(root).record_use(item_id, state.project_id, key)
        except (OSError, sqlite3.Error, LookupError, ValueError):
            logger.warning('Could not record wording use for %s',item_id,exc_info=True)


def changed_origin(chapter, edits, record):
    from .chapters import _word_contents
    paragraphs = [value for kind,value in _word_contents(chapter,edits) if kind=='paragraph']
    value = '\n'.join(p.replace('\n','\u2028') for p in paragraphs)
    return {'origin':'confirmed' if record else 'manual' if value.strip() else 'cleared',
            'text':value, 'template_id':next((e['pattern_id'] for e in edits if e.get('pattern_id')), '')}


def refresh_after_evidence(service, state, context):
    """Update only owned draft wording on the exact retained branch about to be saved."""
    output = state.outputs[-1]
    if not service.read_information or not context.get('steps'):
        return state
    if output['operation'] not in {'result_update','llcr_update','batch_assembly','force_update',
                                    'project_information','verdict_update','force_reconciliation'}:
        return state
    from .chapters import _review_record
    if protected_wording(service, state, output, 2) or _review_record(state, output):
        return state
    info = service.read_information(state.project_id,context)
    if not info.basic_confirmed:
        return state
    original = ReportSource(**output['artifact'])
    path = service.assets.path(state.project_id, original)
    writer = WordChapters()
    chapters = [c for c in writer.inspect(path) if c['number']==2]
    if len(chapters)!=1:
        return state
    chapter = chapters[0]
    origin = provenance(service,state,output,chapter)
    if origin['origin'] not in {'system','placeholder'}:
        return state
    if any(b['kind']!='paragraph' or not b['editable'] for b in chapter['blocks']):
        return state
    decision = describe(service,state,context,output,chapter,info)
    # No longer supported by this scope: withdraw an old unreviewed auto-claim.
    suggested = decision.get('suggestion') or DRAFT
    current = text_of(chapter)
    if current == suggested:
        return state
    edits = narrative_edits(chapter['blocks'], [line.replace('\u2028','\n') for line in suggested.split('\n')])
    remap = {}
    with TemporaryDirectory(prefix='connlab-wording-') as folder:
        target = Path(folder)/'updated.docx'
        if not writer.apply(path,target,chapter['id'],edits,photo_result=remap):
            return state
        resolved = [c for c in writer.inspect(target) if c['number']==2]
        if len(resolved)!=1 or text_of(resolved[0])!=suggested:
            raise ReportAuthoringConflict('The generated conclusion changed during Word verification.')
        data = target.read_bytes()
    artifact = replace(original,sha256=sha256(data).hexdigest(),size_bytes=len(data))
    from .internal_state import uses_report_content
    if uses_report_content(state):
        service.assets.stage_report(state.project_id, artifact, data)
    else:
        service.assets.retain(state.project_id, artifact, data)
    previous = current if current!=DRAFT else ''
    evidence = {**output['evidence'],**remap,'wording':{**output['evidence'].get('wording',{}),
        '2':dict(text=suggested,origin='placeholder' if suggested==DRAFT else 'system',
                 previous=previous,template_id=decision.get('selected_id',''))}}
    if remap.get('paragraph_remap'):
        from .sample_photos import relocate_mapping
        state = replace(state,mappings=tuple(relocate_mapping(m,remap['paragraph_remap']) for m in state.mappings))
    updated = {**output,'artifact':asdict(artifact),'evidence':evidence}
    return replace(state,outputs=(*state.outputs[:-1],updated))
