"""Project one workbook into independent, reviewable Matrix step measurements."""
from dataclasses import replace
from hashlib import sha256
import json
import re
from uuid import uuid4

from backend.domain.electrical_workbook_blocks import electrical_blocks, step_families, workbook_component
from backend.domain.electrical_workbook_summary import result_text
from backend.domain.report_authoring import ReportAuthoringConflict
from backend.domain.resistance_workbook_blocks import cr_blocks, llcr_blocks


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False).encode()).hexdigest()


def group_key(value):
    return re.sub(r'^group\s+', '', value.strip(), flags=re.I).casefold()


# A source that names two steps or has an incomplete suffix requires an explicit choice.
STEP_PUNCTUATION = str.maketrans('（）［］：＃，、；／＆－', '()[]:#,,;/&-')
# Detect an explicit reference even when its punctuation cannot be parsed.
# Otherwise a single candidate or "Initial" could silently select its parent.
STEP_REFERENCE = re.compile(r'\bsteps?(?=\d|\b)(?=[\W_]*(?:(?:no|number)(?=\d|\b)[\W_]*)?(?:\d|\(|\[))')
STEP_TOKEN = re.compile(
    r'\s*\.?\s*(?:(?:no|number)\.?\s*)?[:#]?\s*'
    r'(\d+(?:[a-z]+|\s*\(\s*[a-z0-9]+\s*\))?)(?=$|[\s,:;)]|\.(?!\w))'
)
UNRESOLVED_STEP_TAIL = re.compile(
    r'\s+(?:[b-z]\b|a\b(?!\s+[a-z]{2,}))|\s*(?:\(|\[)|'
    r'\s*(?:[/&,;–—-]|and\b|or\b|to\b|through\b)\s*(?:\d|\(|\[|[a-z]\b)'
)


def _step_key(value):
    return re.sub(r'\s*([()])\s*', r'\1', value.strip().casefold().translate(STEP_PUNCTUATION))


def target_options(item, steps):
    candidates = [s for s in steps if item['metric'] in step_families(s)]
    # An IR-only Matrix cannot receive a DWV result even by explicit override.
    if not candidates:
        return [], None, 'No confirmed Matrix step for this measurement.'
    group = group_key(item['group'])
    sheet_group = group_key(item.get('sheet_group',''))
    scope = [s for s in candidates if group_key(s['group_label']) == (group or sheet_group)]
    if group and sheet_group and group != sheet_group:
        return candidates, None, f"Sheet {item['sheet_name']} and block {item['anchor']} (Group {item['group']}) disagree."
    if not scope:
        return candidates, None, 'Select the Group for this source block.'
    stage = item['stage'].casefold().translate(STEP_PUNCTUATION)
    reference = STEP_REFERENCE.search(stage)
    if reference:
        tail = stage[reference.end():]
        token = STEP_TOKEN.match(tail)
        if token and not STEP_REFERENCE.search(tail) and not UNRESOLVED_STEP_TAIL.match(tail[token.end():]):
            source_step = _step_key(token[1])
            matches = [s for s in scope if _step_key(s['step_token']) == source_step]
            if len(matches) == 1:
                return candidates, matches[0], ''
        return candidates, None, 'Source Step is absent or ambiguous in this Matrix.'
    if len(scope) == 1:
        return candidates, scope[0], ''
    # Initial/final are unambiguous chronological endpoints only for a unique
    # pair of numeric occurrences. Named intermediate or repeated stages need review.
    if len(scope)==2 and len({s['step_token'] for s in scope})==2 and all(s['step_token'].isdigit() for s in scope):
        ordered = sorted(scope, key=lambda s:int(s['step_token']))
        if re.search(r'\binitial\b',stage):
            return candidates, ordered[0], ''
        if re.search(r'\bfinal\b',stage):
            return candidates, ordered[-1], ''
    return candidates, None, 'Several Matrix steps measure this item. Confirm the source stage.'


def _inspect(service, project_id, request, read_workbook):
    state, context = service._editable(project_id,request['expected_revision'])
    source = service._source(state, request['source_id'])
    if source.role not in {'evidence','cr'} or not source.file_name.lower().endswith('.xlsx'):
        raise ValueError('Select a retained electrical XLSX workbook.')
    latest = next(s for s in reversed(state.sources) if service._source_family(s)==service._source_family(source))
    if latest.source_id!=source.source_id:
        raise ReportAuthoringConflict('A newer version of this workbook is available. Review its current source.')
    tables = read_workbook(service.assets.read(project_id,source),source.file_name)
    summary = next((t for t in tables if t.sheet_name.casefold()=='summary'),None)
    project_dl = context['dl_number'].upper()
    dl_pattern = re.compile(r'\bDL-\d{4}-\d{2}-\d{3}[a-z]?(?![a-z0-9])', re.I)
    file_labels = dl_pattern.findall(source.file_name)
    blocks = []
    for sheet in tables:
        blocks.extend(electrical_blocks(sheet))
        blocks.extend(cr_blocks(sheet))
        blocks.extend(llcr_blocks(sheet,summary))
    dataset = None
    if service.sections and any(b['metric']=='llcr' for b in blocks):
        dataset, _ = service.sections.current_llcr_dataset(project_id,context['matrix_id'])
    for b in blocks:
        b['candidates'], b['target'], b['reason'] = target_options(b,context['steps'])
        if dataset and b['metric']=='llcr' and dataset.source.sha256==source.sha256:
            b['issues'].append('This workbook already supplies the current Matrix LLCR dataset. Use its existing step results.')
        ids = [*file_labels, *(dl for label in b.get('project_labels',[]) for dl in dl_pattern.findall(label))]
        foreign = {identity.upper() for identity in ids if project_dl and identity.upper()!=project_dl}
        if foreign:
            b['issues'].append('Workbook identifies another project (' + ', '.join(sorted(foreign)) + '). Review its applicability as related-report evidence.')
        rows = b['records']
        kind = 'electrical' if b['metric'] in {'dwv','ir'} else 'resistance_stages'
        b['kind'] = kind
        b['data'] = {'sheet_name':b['sheet_name'], 'workbook_metric':b['metric'],
                     'workbook_component':workbook_component(b),
                     'quantity':kind, 'unit':'', 'rows':rows, 'selection_confirmed':True,
                     'missing':not rows or any(r['missing'] for r in rows)}
        b['summary'] = result_text(b['data'])
        b['breakdown_sources'] = b.get('breakdown_sources',{})
        b['other_gaps'] = any(r['value'] is None or not r.get('voltage_v') or not r.get('duration_s')
                              for r in rows) if b['metric']=='dwv' else b['data']['missing']
        b['statistics'] = {rule: result_text({**b['data'],'report_statistic':rule})
                           for rule in ('maximum','minimum','mean','range')} if kind == 'resistance_stages' else {}
        b['record_count'] = len(rows)
        b['confirmed'] = [r['result_id'] for r in state.results
            if r['source_id']==source.source_id and r['matrix_id']==context['matrix_id']
            and r.get('profile',{}).get('workbook_block')==b['block_id']]
    grouped = {}
    for item in blocks:
        target = item['target']
        if target:
            key = (target['group_id'], target['row_id'], target['step_token'], workbook_component(item))
            grouped.setdefault(key, []).append(item)
    for items in grouped.values():
        if len(items) > 1:
            for item in items:
                item['target'] = None
                item['reason'] = 'Multiple source blocks identify this step and measurement. Assign each applicable block explicitly.'
    return state, context, source, blocks


def _public(b):
    return {k:b[k] for k in ('block_id','sheet_name','anchor','metric','stage','group','summary','record_count','issues',
                               'candidates','target','reason','confirmed','statistics','breakdown_sources','other_gaps')} | {
            'missing': b['data']['missing'], 'records': b['records']}


def preview(service, project_id, request, read_workbook):
    _, context, source, blocks = _inspect(service, project_id, request, read_workbook)
    payload = {'source_id':source.source_id,'source_sha256':source.sha256,'matrix_id':context['matrix_id'],
               'blocks':[_public(b) for b in blocks]}
    return {**payload,'preview_sha256':fingerprint(payload)}


def confirm(service, project_id, request, read_workbook):
    state, context, source, blocks = _inspect(service,project_id,request,read_workbook)
    payload = {'source_id':source.source_id,'source_sha256':source.sha256,'matrix_id':context['matrix_id'],
               'blocks':[_public(b) for b in blocks]}
    if fingerprint(payload)!=request['preview_sha256']:
        raise ReportAuthoringConflict('The source, Matrix, or block decisions changed. Preview again.')
    indexed = {b['block_id']: b for b in blocks}
    seen = set()
    additions = []
    group_labels = {s['group_label'] for s in context['steps']}
    submitted = {choice['block_id']: choice for choice in request['blocks']}
    required_by_target = {}
    for item in blocks:
        target = submitted.get(item['block_id']) or item['target']
        if target and workbook_component(item) in {'llcr:power','llcr:signal'}:
            key = tuple(target[k] for k in ('group_id','row_id','step_token'))
            required_by_target.setdefault(key,set()).add(workbook_component(item))
    for choice in request['blocks']:
        key = choice['block_id']
        b = indexed.get(key)
        if not b or key in seen or b['issues']:
            raise ValueError('Select a valid source block exactly once and resolve source errors first.')
        seen.add(key)
        target = next((s for s in b['candidates'] if all(s[k]==choice[k] for k in ('group_id','row_id','step_token'))),None)
        if not target:
            raise ValueError('Choose a current Matrix step for this measurement type.')
        if target != b['target'] and not choice['mapping_reason'].strip():
            raise ValueError(f"{b['sheet_name']}!{b['anchor']}: explain the confirmed source-to-step assignment.")
        outcome = choice['outcome']
        data = b['data']
        if b['kind'] == 'resistance_stages':
            from backend.application.matrix_result_intent import resistance_issue
            if issue := resistance_issue(context, target, data):
                raise ValueError(issue)
        observed_cell = choice.get('breakdown_cell','')
        if observed_cell:
            observed = b['breakdown_sources'].get(observed_cell)
            if not observed:
                raise ValueError('Select an explicitly recorded breakdown observation in the source block.')
            if outcome=='pass' and observed['observation']=='breakdown':
                raise ValueError('A recorded breakdown requires engineering review before acceptance.')
            rows = [{**r,'breakdown':observed['observation'],'raw_breakdown':observed['raw'],
                     'missing':r['value'] is None or not r['voltage_v'] or not r['duration_s'],
                     'source_cells':{**r['source_cells'],'breakdown':observed_cell}} for r in data['rows']]
            data = {**data,'rows':rows,'missing':not rows or any(r['missing'] for r in rows)}
        if outcome!='pending' and (data['missing'] or not choice['acceptance_reason'].strip()):
            raise ValueError('A report decision needs complete observations and project acceptance evidence.')
        profile = {'workbook_block':key, 'sheet_name':b['sheet_name'], 'anchor':b['anchor'],
                   'stage':b['stage'],'metric':b['metric'],'mapping_reason':choice['mapping_reason'].strip(),
                   'single_group_label':next(iter(group_labels)) if len(group_labels)==1 else ''}
        if workbook_component(b) in {'llcr:power','llcr:signal'}:
            identity = tuple(target[k] for k in ('group_id','row_id','step_token'))
            profile['required_components'] = sorted(required_by_target[identity])
        if b['statistics']:
            statistic = choice.get('statistic','maximum')
            if statistic not in b['statistics']:
                raise ValueError('Choose a supported resistance statistic.')
            data = {**data, 'report_statistic':statistic}
        result = {'kind':b['kind'],'matrix_id':context['matrix_id'],'source_id':source.source_id,
                  'source_sha256':source.sha256,'target':target,'profile':profile,'data':data,
                  'outcome':outcome,'acceptance_reason':choice['acceptance_reason'].strip()}
        digest = fingerprint(result)
        if any(r.get('preview_sha256')==digest for r in state.results):
            continue
        additions.append({**result,'preview_sha256':digest,'result_id':uuid4().hex,
                          'confirmed_at':service._now(),'confirmed_by':request['confirmed_by'].strip()})
    if not additions:
        return state
    current, current_context = service._editable(project_id,state.revision)
    if current_context != context:
        raise ReportAuthoringConflict('The confirmed Matrix changed during electrical review.')
    return service.repository.save(replace(current,results=(*current.results,*additions)),current.revision)

