"""The library is local. No project draft, original Word file or Chapter 6 decision is updated."""
from hashlib import sha256
from io import BytesIO

from docx import Document

from tests.integration.test_internal_report_generation_api import lab
from tests.integration.test_report_candidates import discovery


URL = '/api/projects/P1/report-workspace/authoring/wording'
NAME = 'DL-2026-11-001 Qualification Report_Rev_A.docx'


def test_conclusions_offer_complete_independent_templates_without_inheriting_facts(lab):
    client = lab['client']
    available = client.get(URL, params={'chapter': 2}).json()
    assert [t['name'] for t in available[:8]] == [
        'Tested items · Specification', 'All test items · Specification', 'Tested items · Short',
        'Samples · Short', 'Section · Specification', 'Single test · Specification',
        'Temperature rise', 'Temperature rise · Airflow',
    ]
    assert all('{{statement}}' not in item['text'] for item in available[:8])
    short = available[3]
    body = 'The samples successfully completed the tested items and met the specified requirements.'
    assert short['text'] == body
    preview = client.post(URL + '/preview', json=dict(chapter=2, text=body, scenario='auto')).json()
    assert not preview['warnings'] and preview['text'] == body and preview['name'] == short['name']
    data = dict(chapter=2, scenario=preview['scenario'], name=preview['name'], text=body, auto_name=True)
    saved = client.post(URL, json=data).json()
    assert saved['reused'] and saved['id'] == short['id']
    assert [t['id'] for t in client.get(URL, params={'chapter': 2}).json()] == [t['id'] for t in available]
    assert client.post(URL, json=dict(data, text=body.replace('samples', 'old Alpha connectors'))).status_code == 422
    assert client.post(URL, json=dict(data, text=body.replace('tested items', 'all test items'))).status_code == 422
    assert client.post(URL, json=dict(data, text=body.replace('samples', 'CPI-500'))).status_code == 422


def test_short_complete_conclusions_are_draft_wording_without_embedded_evidence(lab):
    client = lab['client']
    for text, kind in [('The samples met the specified requirements.', 'tested_pass'),
                       ('The samples passed all tests.', 'all_pass')]:
        preview = client.post(URL+'/preview', json=dict(chapter=2, text=text, scenario='auto')).json()
        assert not preview['warnings'] and preview['scenario'] == kind, preview
        payload = dict(chapter=2, scenario=kind, text=text, name=preview['name'], auto_name=True)
        saved = client.post(URL, json=payload)
        assert saved.status_code == 200 and saved.json()['text'] == text
        assert client.post(URL, json=payload).json()['reused']
        assert client.post(URL, json=dict(payload, text=text+' Lot 421.')).status_code == 422


def history(*, edition='Internal', purpose=None, punctuation=False, project='DL-2026-11-001'):
    doc = Document()
    heading = 'LABORATORY' if edition == 'Internal' else 'CUSTOMER'
    doc.sections[0].header.paragraphs[0].text = heading + ' TEST REPORT\n' + project + ' Rev. A'
    doc.add_paragraph('1. PURPOSE')
    doc.add_paragraph(purpose or ('This report summarizes the qualification testing conducted on connector K42 '
                                  'to assess the conformance to AFCI product specification GS-01-1234 (Rev. 1).'))
    if punctuation:
        doc.add_paragraph('.')
    doc.add_paragraph('2. CONCLUSIONS')
    doc.add_paragraph('The connector K42 successfully completed the tested items and met the specified '
                      'requirements of AFCI product specification GS-01-1234 (Rev. 1).')
    doc.add_paragraph('3. SAMPLE DESCRIPTION')
    doc.add_paragraph('6. TEST RESULTS')
    blob = BytesIO()
    doc.save(blob)
    return blob.getvalue()


def test_wording_preview_may_overlap_a_project_write_but_changes_cannot(lab):
    from backend.infrastructure.files.generation_journal import GenerationJournal

    journal = GenerationJournal(lab['settings'].data_dir / 'project_folder_generation')
    with journal.lock('P1'):
        response = lab['client'].post(URL + '/preview', json={'chapter': 1, 'text': 'Qualification test.'})
        assert response.status_code == 200, response.text
        blocked = lab['client'].post(URL, json={
            'chapter': 1, 'name': 'New', 'text': 'Qualification test.', 'scenario': 'qualification',
        })
        assert blocked.status_code == 409
        assert 'already running' in blocked.text
        package = lab['client'].get(URL + '/purpose-templates/export').json()
        package['templates'] = [dict(scenario='custom', text='Review {{product}}.')]
        plan = _transfer(lab['client'], package)
        error = _transfer(lab['client'], package, plan['token'], success=False)
        assert 'already running' in str(error)
    assert _transfer(lab['client'], package)['token'] == plan['token']


def test_save_preview_and_version_routes_leave_project_untouched(lab):
    client = lab['client']
    source = {'chapter': 1, 'scenario': 'qualification', 'values': {'product': 'Q41', 'specification': 'GS-01-1234'},
              'text': 'This report documents qualification testing on Q41 under GS-01-1234.'}
    response = client.post(URL + '/preview', json=source)
    assert response.status_code == 200, response.text
    result = response.json()
    assert not result['warnings'] and '{{product}}' in result['text'] and '{{specification}}' in result['text']
    pattern = dict(chapter=1, name='Short', scenario='qualification', text=result['text'])
    saved = client.post(URL, json=pattern)
    assert saved.status_code == 200, saved.text
    identifier = saved.json()['id']
    preferred = client.post(f'{URL}/{identifier}/status', json={'chapter': 1, 'action': 'prefer'})
    assert preferred.json()['preferred']
    version = dict(pattern, text=result['text'].replace('documents', 'describes'), version_of=identifier)
    assert client.post(URL, json=version).json()['version'] == 2
    assert client.post(URL, json=version).status_code == 422
    assert client.post(URL, json=dict(pattern, text=source['text'])).status_code == 422
    assert client.post(URL, json=dict(chapter=2, name='All', scenario='all_pass', text='All samples passed.')).status_code == 422
    assert client.get('/api/projects/P1/report-workspace/purpose').json()['revision'] == 0
    active = client.get(URL, params={'chapter': 1}).json()
    assert all(item['id'] != identifier for item in active)
    assert [item['version'] for item in active if item['preferred']] == [2]


def test_purpose_title_updates_on_edit_preserving_search_history_and_identity(lab):
    client = lab['client']
    active = lambda: client.get(URL, params={'chapter': 1}).json()
    seed = next(t for t in active() if t['id'] == 'seed-p01')
    assert seed['name'] == 'Qualification · AFCI product specification'
    assert 'Qualification' in seed['name_aliases']
    source = dict(chapter=1, scenario='qualification', text=seed['text'], version_of=seed['id'])
    preview = client.post(URL + '/preview', json=dict(source, text=source['text'].replace('summarizes','describes'))).json()
    assert preview['name'] == seed['name']
    unchanged = client.post(URL, json=dict(source, name='Qualification', auto_name=True)).json()
    assert unchanged['id'] == seed['id'] and unchanged['version'] == 1
    revised = dict(source, text='Qualification testing on {{product}} in accordance with {{specification}}.')
    proposal = client.post(URL + '/preview', json=revised).json()
    assert proposal['name'] != seed['name'] and 'named specification' in proposal['name'].lower()
    updated = client.post(URL, json=dict(revised, name=seed['name'], auto_name=True)).json()
    assert updated['name'] == proposal['name'] and updated['version'] == 2
    current = next(t for t in active() if t['id'] == updated['id'])
    assert seed['name'] in current['name_aliases'] and 'Qualification' in current['name_aliases']
    assert current['series'] == seed['series']
    duplicate = client.post(URL, json=dict(revised, name='Other', auto_name=True, version_of=None)).json()
    assert duplicate['reused'] and duplicate['name'] == updated['name'] and duplicate['id'] == updated['id']
    assert client.get('/api/projects/P1/report-workspace/purpose').json()['revision'] == 0


def test_add_purpose_reuses_the_saved_entry_and_keeps_distinct_fields_and_paragraphs(lab):
    client = lab['client']
    body = "Assess {{product}} under {{specification}} for the customer's special requirements."
    pattern = dict(chapter=1, name='Example', text=body, scenario='custom')
    saved = client.post(URL, json=pattern).json()
    duplicate = client.post(URL, json=dict(pattern, name='Alternate title',
        text=body.replace('Assess ', 'ASSESS\u00a0  ').replace("'", "’").replace('.', ' .'))).json()
    assert duplicate['reused'] is True and duplicate['id'] == saved['id']
    assert duplicate['name'] == saved['name'] and duplicate['version'] == 1
    assert not saved.get('reused')
    texts = (body.replace('under', '\nunder'), body.replace('under', '\u2028under'),
             body.replace('{{specification}}', '{{test_standard}}'))
    distinct = [client.post(URL, json=dict(pattern, text=text)).json() for text in texts]
    assert len({saved['id'], *(item['id'] for item in distinct)}) == 4
    templates = client.get(URL, params={'chapter':1}).json()
    assert sum(item['id'] == saved['id'] for item in templates) == 1
    assert not any('reused' in item for item in templates)


def test_purpose_auto_recognizes_project_specification_before_classifying_reusable_wording(lab):
    result = lab['client'].post(URL + '/preview', json={
        'chapter': 1, 'scenario': 'auto',
        'text': "This report summarizes the Humidity Test conducted on B24 in accordance with GS-78-56 "
                "and the customer's special requirements.",
        'values': {'product': 'B24', 'test_item': 'Humidity Test', 'specification': 'GS-78-56'},
    }).json()
    assert not result['warnings']
    assert result['scenario'] == 'spec_customer'
    assert {'{{test_item}}', '{{product}}', '{{specification}}'} <= set(result['text'].split())

    qualification = lab['client'].post(URL + '/preview', json={
        'chapter': 1, 'scenario': 'auto',
        'text': 'This report summarizes the Qualification test conducted on B24 under GS-78-56.',
        'values': {'product': 'B24', 'test_item': 'Qualification test', 'specification': 'GS-78-56'},
    }).json()
    assert not qualification['warnings']
    assert qualification['scenario'] == 'qualification'
    assert '{{test_item}}' in qualification['text']

    edited = lab['client'].post(URL + '/preview', json={
        'chapter': 1, 'scenario': 'auto',
        'text': qualification['text'].replace('summarizes', 'describes'),
        'values': {'product': 'B24', 'test_item': 'Qualification test', 'specification': 'GS-78-56'},
    }).json()
    assert not edited['warnings']
    assert edited['scenario'] == 'qualification'


def test_restoring_purpose_recovers_preference_without_replacing_a_new_choice(lab):
    client = lab['client']
    seed = next(item for item in client.get(URL, params={'chapter': 1}).json()
                if item['scenario'] == 'qualification')
    saved = client.post(URL, json=dict(chapter=1, name='Alternative', scenario='qualification',
                                      text=seed['text'].replace('summarizes', 'describes'))).json()

    def change(item, action):
        response = client.post(f"{URL}/{item['id']}/status", json=dict(chapter=1, action=action))
        assert response.is_success, response.text
        return response.json()

    assert change(seed, 'prefer')['preferred']
    assert change(seed, 'archive')['status'] == 'archived'
    assert change(seed, 'undo_archive')['preferred']
    change(seed, 'archive')
    change(saved, 'prefer')
    assert not change(seed, 'restore')['preferred']
    assert [item['id'] for item in client.get(URL, params={'chapter': 1}).json()
            if item['preferred']] == [saved['id']]


def test_purpose_export_and_import_shares_only_available_wording_across_computers(lab, tmp_path):
    from backend.infrastructure.files.report_wording import WordingLibrary

    client = lab['client']
    path = URL + '/purpose-templates'
    source = WordingLibrary(tmp_path / 'source', project_label='Private file location')
    first = source.save(dict(chapter=1, name='Local name', scenario='custom',
                             text='Visual inspection of {{product}}.'), project_id='Private')
    source.change(1, first['id'], 'prefer')
    source.change(1, source.list(1)[0]['id'], 'archive')
    package = source.export_purpose()
    assert all(set(row) == {'text', 'scenario'} for row in package['templates'])
    assert len(package['templates']) == len(source.list(1)) > 8
    assert 'Private' not in str(package) and 'Local name' not in str(package)
    source_before = source.manage(1)

    def entries(chapter=1):
        return client.get(URL + '/manage', params={'chapter': chapter}).json()

    local = entries()
    conclusions = entries(2)
    seed = local[1]
    assert client.post(URL + '/' + seed['id'] + '/status', json={'chapter': 1, 'action': 'archive'}).is_success
    before = entries()
    new = package['templates'][-1]
    package['templates'].extend([dict(new, text='Visual   inspection of {{product}} .'),
                                 dict(new, text='Visual inspection of {{test_item}}.'),
                                 dict(new, text='Test GS-78-56 passed.'),
                                 dict(new, preferred=True), dict(new, text='{{unknown}}')])
    preview = _transfer(client, package)
    assert len(preview['new_templates']) == 2 and len(preview['errors']) == 3
    assert preview['skipped'] == len(source.list(1))
    assert entries() == before
    result = _transfer(client, package, preview['token'])
    assert result['imported'] == 2 and result['skipped'] == preview['skipped']
    after = entries()
    assert after[:-2] == before and entries(2) == conclusions
    assert all(not t['preferred'] and not t['sources'] and not t['uses'] for t in after[-2:])
    assert after[-2]['name'] == 'Visual inspection'
    assert _transfer(client, package)['new_templates'] == []
    assert entries() == after
    download = client.get(path + '/export')
    assert download.is_success and '.json' in download.headers['content-disposition']
    assert download.json() == dict(format='connlab.purpose-templates', chapter=1, version=1,
                                   templates=[dict(scenario=t['scenario'], text=t['text'])
                                              for t in after if t['status'] == 'available'])
    assert source.manage(1) == source_before


def _transfer(client, package, token=None, *, success=True, chapter=1):
    import json

    content = package if isinstance(package, bytes) else json.dumps(package).encode('utf-8-sig')
    route = '/purpose-templates/' if chapter == 1 else '/conclusion-templates/'
    response = client.post(URL + route + ('import' if token else 'preview'),
                           files={'file': ('share.json', content, 'application/json')},
                           data={'token': token} if token else {})
    if success:
        assert response.is_success, response.text
    else:
        assert 400 <= response.status_code < 500, response.text
    return response.json()


def test_conclusions_transfer_converts_legacy_statements_without_cross_chapter_import(lab):
    client = lab['client']
    path = URL + '/conclusion-templates/export'
    purpose = client.get(URL + '/purpose-templates/export').json()
    download = client.get(path)
    assert 'ConnLab-Conclusions-' in download.headers['content-disposition']
    package = download.json()
    assert package['chapter'] == 2
    _transfer(client, package, success=False)
    _transfer(client, purpose, chapter=2, success=False)
    legacy = 'The {{product}} {{statement}} of AFCI product specification {{specification}}.'
    variant = package['templates'][3]['text'].replace('successfully completed', 'completed')
    rows = [*package['templates'],
            *(dict(scenario=kind, text=legacy) for kind in ('tested_pass', 'section_pass', 'all_pass', 'single_pass')),
            dict(scenario='tested_pass', text=variant),
            dict(scenario='tested_pass', text=variant.replace(' ', '   ')),
            dict(scenario='tested_pass', text=variant.replace('samples', 'samples of DL-2026-01-552')),
            dict(scenario='section_pass', text=variant)]
    shared = dict(package, templates=rows)
    preview = _transfer(client, shared, chapter=2)
    assert len(preview['errors']) == 2, preview
    assert preview['skipped'] == len(rows) - 3
    added, = preview['new_templates']
    assert added['text'] == variant and added['name'].startswith('Samples · Short')
    stale = dict(package, templates=rows[:-4])
    _transfer(client, stale, preview['token'], chapter=2, success=False)
    result = _transfer(client, shared, preview['token'], chapter=2)
    assert result['imported'] == 1
    assert _transfer(client, shared, chapter=2)['new_templates'] == []
    after = client.get(path).json()
    assert after['templates'] == package['templates'] + [dict(scenario='tested_pass', text=variant)]
    assert client.get(URL + '/purpose-templates/export').json() == purpose


def test_editing_the_scope_keeps_the_prior_template_and_separate_preferences(lab):
    client = lab['client']
    def active():
        return client.get(URL, params={'chapter': 2}).json()
    original = active()[3]
    assert client.post(URL + '/' + original['id'] + '/status', json={'chapter': 2, 'action': 'prefer'}).is_success
    new_body = original['text'].replace('the tested items', 'all test items')
    proposal = client.post(URL + '/preview', json=dict(chapter=2, text=new_body, version_of=original['id'])).json()
    assert proposal['scenario'] == 'all_pass' and not proposal['warnings']
    variant = dict(chapter=2, scenario=proposal['scenario'], text=proposal['text'], name=proposal['name'],
                   auto_name=True, version_of=original['id'])
    saved = client.post(URL, json=variant).json()
    assert saved['saved_variant'] and saved['series'] != original['series'] and not saved['preferred']
    assert [t['id'] for t in active() if t['preferred']] == [original['id']]
    repeat = client.post(URL, json=variant).json()
    assert repeat['reused'] and repeat['id'] == saved['id']


def test_purpose_transfer_rejects_wrong_packages_and_stale_confirmation(lab):
    client = lab['client']
    path = URL + '/purpose-templates/export'
    before = client.get(path).json()
    new = dict(scenario='custom', text='Check {{product}}.')
    package = dict(before, templates=[new])
    for bad in [b'{', b'\xff', [], dict(package, chapter=2), dict(package, version=True),
                dict(package, version=999), dict(package, templates=None)]:
        _transfer(client, bad, success=False)
    preview = _transfer(client, package)
    _transfer(client, dict(package, templates=[dict(new, text='Other wording.')]), preview['token'], success=False)
    assert client.get(path).json() == before
    assert client.post(URL, json=dict(new, chapter=1, name='Created meanwhile')).is_success
    _transfer(client, package, preview['token'], success=False)
    assert len(client.get(path).json()['templates']) == len(before['templates']) + 1


def test_folder_import_filters_and_caches_by_content_and_review_is_explicit(lab, monkeypatch):
    client = lab['client']
    normal = history()
    files = [(NAME, normal), ('~$ignore.docx', normal), ('Application Form.docx', normal),
             ('damaged.docx', b'broken'), (NAME.replace('001 ', '001-CR '), history(edition='Customer')),
             ('matrix.docx', normal), ('Appendix A.docx', normal), ('Test record.docx', normal)]
    response = client.post(URL + '/inspect', files=[('files', file) for file in files],
                           data={'locations': ['2026/project/' + name for name, _ in files]})
    assert response.status_code == 200, response.text
    results = response.json()
    assert sum(bool(r.get('skipped')) for r in results) == 5
    assert results[3]['error']
    internal, customer = results[0], results[4]
    assert internal['label'] == 'DL-2026-11-001 · Internal · Rev A'
    assert 'Customer' in customer['label']
    digest = sha256(normal).hexdigest()
    assert not internal['reused'] and internal['digest'] == digest
    first, second = internal['chapters']
    assert '{{product}}' in first['text'] and 'K42' not in first['text']
    assert '{{statement}}' in second['text'] and 'passed' not in second['text']
    assert 'K42' in first['original'] and not first['reviewed']
    before = client.get(URL, params={'chapter': 1}).json()
    decision = dict(chapter=1, digests=[digest, customer['digest']],
                    candidate={key: first[key] for key in ('text', 'name', 'scenario')})
    assert client.post(URL + '/review', json=dict(decision, candidate=dict(
        decision['candidate'], text='Do not mix this wording.'))).status_code == 422
    saved = client.post(URL + '/review', json=decision)
    assert saved.status_code == 200, saved.text
    item = saved.json()
    assert item['status'] == 'candidate' and item['uses'] == 0
    assert client.get(URL, params={'chapter': 1}).json() == before
    assert client.post(URL + '/review', json=decision).status_code == 422
    identifier = item['id']
    for action, expected in (('archive', 'archived'), ('restore', 'candidate'), ('enable', 'available')):
        result = client.post(f'{URL}/{identifier}/status', json=dict(chapter=1, action=action))
        assert result.json()['status'] == expected
    active = client.get(URL, params={'chapter': 1}).json()
    assert len(active) == len(before) + 1
    labels = next(item['source_labels'] for item in active if item['id'] == identifier)
    assert '2026/project/' + NAME in labels and internal['label'] in labels

    def no_parse(*args):
        raise AssertionError('An unchanged or renamed report must not be parsed again.')

    monkeypatch.setattr('backend.infrastructure.files.report_wording_import.read_history', no_parse)
    known, changed, invalid = client.post(URL + '/scan', json=[
        dict(location='Moved/' + NAME, digest=digest), dict(location=NAME, digest='a' * 64),
        dict(location='../outside.docx', digest=digest)]).json()
    assert known['reused'] and known['chapters'][0]['reviewed'] and not known['chapters'][1]['reviewed']
    assert changed is None and invalid['error']
    cached = client.post(URL + '/inspect', files={'files': (NAME, normal)}, data={'locations': 'Moved/' + NAME})
    assert cached.json()[0]['reused']
    entries = client.get(URL + '/manage', params={'chapter': 1}).json()
    saved_entry = next(e for e in entries if e['id'] == identifier)
    assert saved_entry['uses'] == 0 and len(saved_entry['sources']) == 2
    paired = client.post(URL + '/review', json=dict(chapter=2, digests=decision['digests'],
                         candidate={key: second[key] for key in ('text','name','scenario')}))
    assert paired.status_code == 200, paired.text
    conclusion = next(row for row in client.get(URL, params={'chapter': 2}).json() if row['id'] == paired.json()['id'])
    assert conclusion['paired_purposes'] == {'qualification': 1} and conclusion['uses'] == 0
    assert {s['location'] for s in saved_entry['sources']} == {'Moved/' + NAME, customer['location']}


def scan_one(client, project, *, name=None):
    filename = name or NAME.replace('DL-2026-11-001', project)
    contents = history(project=project)
    result = client.post(URL + '/inspect', files={'files': (filename, contents)}, data={'locations': filename})
    assert result.status_code == 200, result.text
    return result.json()[0]


def test_import_links_exact_available_purpose_on_cached_and_fresh_scans(lab):
    client = lab['client']
    pending = scan_one(client, 'DL-2026-11-001')
    skipped = scan_one(client, 'DL-2026-11-002')
    assert not pending['chapters'][0]['reviewed']
    assert client.post(URL + '/review', json=dict(chapter=1, digests=[skipped['digest']], candidate=None)).is_success

    proposal = pending['chapters'][0]
    pattern = {key: proposal[key] for key in ('chapter', 'text', 'scenario')}
    saved = client.post(URL, json=dict(pattern, name='Reviewed qualification')).json()
    template_url = f"{URL}/{saved['id']}/status"
    assert client.post(template_url, json=dict(chapter=1, action='prefer')).is_success

    cached = client.post(URL + '/scan', json=[dict(location=NAME, digest=pending['digest'])]).json()[0]
    fresh = scan_one(client, 'DL-2026-11-003')
    assert cached['reused'] and not fresh['reused']
    for result in (cached, fresh):
        assert result['purpose_linked'] and result['chapters'][0]['reviewed']
        assert not result['chapters'][1]['reviewed']
        rescanned = client.post(URL + '/scan', json=[
            dict(location=result['location'], digest=result['digest'])
        ]).json()[0]
        assert rescanned['chapters'][0]['reviewed'] and not rescanned.get('purpose_linked')

    questionable = scan_one(client, 'DL-2026-11-004',
                            name=NAME.replace('001 ', '004-CR '))
    assert questionable['chapters'][0]['warnings'] and not questionable['chapters'][0]['reviewed']
    assert client.post(URL + '/scan', json=[dict(location=skipped['location'], digest=skipped['digest'])]).json()[0][
        'chapters'][0]['reviewed']
    current = next(t for t in client.get(URL, params={'chapter': 1}).json() if t['id'] == saved['id'])
    assert current['version'] == saved['version'] and current['text'] == saved['text']
    assert current['name'] == saved['name'] and current['uses'] == 0 and current['preferred']
    assert cached['label'] in current['source_labels'] and fresh['label'] in current['source_labels']
    assert skipped['label'] not in current['source_labels'] and questionable['label'] not in current['source_labels']
    assert client.get('/api/projects/P1/report-workspace/purpose').json()['revision'] == 0

    assert client.post(template_url, json=dict(chapter=1, action='archive')).is_success
    archived = scan_one(client, 'DL-2026-11-005')
    assert not archived['chapters'][0]['reviewed'] and not archived.get('purpose_linked')


def test_ambiguous_candidates_and_changed_sources_remain_separate(lab):
    client = lab['client']
    files = [(NAME, history()), (NAME, history(punctuation=True))]
    first, updated = client.post(URL + '/inspect', files=[('files', file) for file in files],
                                 data={'locations': [NAME, NAME]}).json()
    assert first['digest'] != updated['digest']
    chapter = updated['chapters'][0]
    assert len(chapter['paragraphs']) == 2 and not chapter['original'].endswith('. .')
    assert any('punctuation' in message for message in chapter['warnings'])
    decision = dict(chapter=1, digests=[first['digest'], updated['digest']],
                    candidate={k:chapter[k] for k in ('name', 'text', 'scenario')})
    assert client.post(URL + '/review', json=decision).status_code == 422
    assert client.post(URL + '/review', json=dict(decision, digests=[updated['digest']], candidate=None)).status_code == 200

def test_unclassified_history_requires_individual_review(lab):
    client = lab['client']
    report = history(purpose='Special project for Acme.')
    source, = client.post(URL + '/inspect', files={'files': (NAME, report)}, data={'locations': NAME}).json()
    purpose = source['chapters'][0]
    assert purpose['warnings'] and purpose['scenario'] == 'custom'
    selection = dict(chapter=1, digests=[source['digest']],
                     candidate={key:purpose[key] for key in ('name','scenario','text')})
    assert client.post(URL + '/review', json=selection).status_code == 422
    selection['candidate']['text'] = 'Special project for {{product}}.'
    candidate = client.post(URL + '/review', json=selection).json()
    assert candidate['status'] == 'candidate' and 'Acme' not in candidate['text']
    assert all(t['id'] != candidate['id'] for t in client.get(URL, params={'chapter':1}).json())


def test_find_wording_includes_unreviewed_sources_but_temporary_inspection_is_read_only(lab):
    client = lab['client']
    before = client.get(URL, params={'chapter': 1}).json()
    report = history(purpose=(
        'This report summarizes the temperature rise testing conducted on CPI 500 connectors '
        'to evaluate the temperature rise at 60 °C elevated ambient temperature '
        'with airflow lower than 0.5m/s. Testing was performed in accordance with the customer’s special requirements.'))
    inspected = client.post(URL + '/history/inspect', files={'file': (NAME, report)})
    assert inspected.status_code == 200, inspected.text
    row = inspected.json()
    assert row['project'] == 'DL-2026-11-001' and row['edition'] == 'Internal' and row['revision'] == 'A'
    assert row['id'] == 'history:' + sha256(report).hexdigest()[:40]
    assert 'CPI 500' in row['original'] and '60 °C' in row['original']
    assert row['text'] == (
        'This report summarizes the {{thermal_test}} conducted on {{product}} '
        'to evaluate the {{thermal_subject}} at an ambient temperature of {{ambient}} '
        'with airflow lower than {{airflow_limit}}. Testing was performed in accordance with {{customer_basis}}.')
    assert client.get(URL + '/history').json() == []
    assert client.post(URL + '/history/inspect', files={'file': (NAME, b'broken')}).status_code == 422
    assert client.post(URL + '/history/inspect', files={'file': ('Test record.docx', report)}).status_code == 422
    assert client.post(URL + '/inspect', files={'files': (NAME, report)}, data={'locations': NAME}).is_success
    assert client.get(URL + '/history').json() == [row]
    assert client.get(URL, params={'chapter': 1}).json() == before


def test_find_wording_reads_only_indexed_copies_including_customer_reports(lab, discovery):
    client, root, index = discovery
    folder = root / 'report folder'
    folder.mkdir()
    for i in range(14):
        (folder / f'other {i}.docx').write_bytes(history())
    path = folder / 'DL-2026-11-001-CR CPI 500 Report_Customer_Rev_A.docx'
    path.write_bytes(history(edition='Customer'))
    (folder / 'CPI 500 corrupt.docx').write_bytes(b'broken')
    (folder / 'CPI 500 Application Form.docx').write_bytes(history())
    index(folder)
    (folder / 'CPI 500 Not indexed.docx').write_bytes(history())
    first = client.get(URL + '/history/index', params={'query': 'CPI 500 温升'}).json()
    assert first['total'] == 16 and first['skipped'] == 1 and first['next_offset'] == 12
    selected = first['items'][0]
    assert selected['edition'] == 'Customer' and selected['location'] == path.name
    assert str(root) not in str(first)
    last = client.get(URL + '/history/index', params={'query': 'CPI 500 温升', 'offset': 12}).json()
    assert last['next_offset'] is None and len(last['items']) == 4
    path.write_bytes(history(purpose='Special testing for OldProduct.'))
    changed = client.get(URL + '/history/index', params={'query': 'CPI 500 温升'}).json()['items'][0]
    assert changed['id'] != selected['id'] and 'OldProduct' not in changed['text']
    assert client.get(URL + '/history').json() == []
