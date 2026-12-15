from pathlib import Path

import pytest

from backend.infrastructure.files.report_chapter_patterns import ChapterPatterns
from backend.infrastructure.files.report_wording import WordingLibrary


def test_reuse_across_projects_versions_and_preferences(tmp_path: Path):
    library = WordingLibrary(tmp_path)
    seed = next(item for item in library.list(1) if item['scenario'] == 'qualification')
    text = seed['text'].replace('summarizes', 'documents')
    variant = dict(chapter=1, name='Qualification', text=text, scenario='qualification')
    first = library.save(variant, project_id='A')
    duplicate = library.save(dict(variant, text=text.replace(' ', '  ')), project_id='B')
    assert first['id'] == duplicate['id'] != seed['id']
    library.change(1, first['id'], 'prefer')
    for _ in range(2):
        library.record_use(first['id'], 'A', 'logical-report')
    second = library.save(dict(variant, text=text.replace('documents', 'describes'),
                               version_of=first['id']), project_id='B')
    assert second['version'] == 2 and second['preferred']
    library.record_use(second['id'], 'A', 'logical-report')
    library.record_use(second['id'], 'B', 'logical-report')
    entries = WordingLibrary(tmp_path).manage(1)
    latest = next(item for item in entries if item['id'] == second['id'])
    assert latest['uses'] == 2 and latest['last_used']
    assert {s['label'] for s in latest['sources']} == {'A', 'B'}
    assert latest['history'][0]['text'] == first['text']
    with pytest.raises(ValueError, match='changed'):
        library.save(dict(variant, version_of=first['id']), project_id='C')
    library.change(1, seed['id'], 'prefer')
    assert [s['id'] for s in library.list(1) if s['preferred']] == [seed['id']]
    assert not library.change(1, seed['id'], 'unprefer')['preferred']
    assert not any(item['preferred'] for item in library.list(1))
    library.change(1, seed['id'], 'prefer')
    library.change(1, seed['id'], 'archive')
    assert all(s['id'] != seed['id'] for s in library.list(1))
    assert library.change(1, seed['id'], 'restore')['preferred']
    latest_seed = next(item for item in library.manage(1) if item['id'] == seed['id'])
    assert [e['action'] for e in latest_seed['events'][:3]] == ['Restored', 'Archived preferred', 'Set preferred']
    old_as_variant = library.save(variant, project_id='B')
    assert old_as_variant['id'] != first['id'] and old_as_variant['uses'] == 0
    assert old_as_variant['version'] == 1
    with pytest.raises(ValueError, match='variant'):
        library.save(dict(variant, scenario='test', text=seed['text'].replace('qualification testing', '{{test_item}}'),
                          version_of=second['id']), project_id='C')


def test_legacy_wording_is_read_only_until_review_and_does_not_duplicate_seeds(tmp_path):
    patterns = ChapterPatterns(tmp_path)
    library = WordingLibrary(tmp_path)
    seed = library.list(1)[0]
    base = dict(source_sha256='', source_name='Rev A', name='Legacy')
    patterns.import_early_purpose(dict(base, id='one', text=seed['text']))
    patterns.import_early_purpose(dict(base, id='two', text='Customer X passed a test.'))
    assert all(item['id'] not in {'one', 'two'} for item in library.list(1))
    entries = library.manage(1)
    assert len([entry for entry in entries if entry['text'] == seed['text']]) == 1
    assert next(entry for entry in entries if entry['id'] == 'two')['status'] == 'candidate'
    assert {s['id'] for s in patterns.list(1)} == {'one', 'two'}


def test_saved_generic_titles_gain_searchable_wording_without_rewriting_versions(tmp_path):
    library = WordingLibrary(tmp_path)
    saved = library.save(dict(chapter=1, name='Other wording (2)', text='Visual inspection of {{product}}.',
                              scenario='custom'), project_id='A')
    custom = library.save(dict(chapter=1, name='My house style', text='Review {{product}}.', scenario='custom'),
                          project_id='B')
    current = {item['id']:item for item in library.list(1)}
    assert current[saved['id']]['name'] == 'Visual inspection'
    assert 'Other wording (2)' in current[saved['id']]['name_aliases']
    assert current[custom['id']]['name'] == 'My house style'
    revised = library.save(dict(chapter=1, name='Other wording (2)', scenario='custom', auto_name=True,
                                version_of=saved['id'], text='Contact resistance of {{product}}.'), project_id='A')
    assert revised['name'] == 'Contact resistance'
    latest = next(i for i in library.manage(1) if i['id'] == revised['id'])
    assert latest['history'][0]['name'] == 'Other wording (2)'
    assert {'Other wording (2)', 'Visual inspection'} <= set(latest['name_aliases'])


def test_automatic_saves_recheck_simultaneous_title_proposals_and_keep_scope(tmp_path):
    library = WordingLibrary(tmp_path)
    proposal = dict(chapter=1, scenario='custom', name='Visual inspection', auto_name=True)
    first = library.save(dict(proposal, text='Visual inspection of {{product}}.'), project_id='A')
    other = library.save(dict(proposal, text='This report describes the visual inspection of {{product}}.'),
                         project_id='B')
    assert first['name'] == 'Visual inspection'
    assert other['name'] == 'Visual inspection · Describes'
    assert first['scenario'] == other['scenario'] == 'custom'
    duplicate = library.save(dict(proposal, text=other['text']), project_id='C')
    assert duplicate['reused'] and duplicate['id'] == other['id'] and duplicate['name'] == other['name']


def test_new_purpose_uses_available_match_before_equivalent_archived_title(tmp_path):
    library = WordingLibrary(tmp_path)
    item = dict(chapter=1, name='Earlier', text='Review {{product}} .', scenario='custom')
    archived = library.save(item, project_id='A')
    library.change(1, archived['id'], 'archive')
    active = library.save(dict(item, name='Current', text='Check {{product}}.'), project_id='B')
    # Both spellings could coexist before Word spacing was normalized on add.
    current = library.save(dict(item, name='Current', text='Review {{product}}.',
                                version_of=active['id']), project_id='B')
    linked = library.save(item, project_id='C')
    assert linked['reused'] and linked['id'] == current['id'] and linked['name'] == 'Current'
    assert all(row['id'] != archived['id'] for row in library.list(1))


def test_review_of_legacy_purpose_with_a_report_number_does_not_require_renaming(tmp_path):
    library = WordingLibrary(tmp_path)
    old_name = 'DL-2026-10-002 test'
    ChapterPatterns(tmp_path).import_early_purpose(dict(id='early', name=old_name,
        text='Check the original samples.', source_name='', source_sha256=''))
    edit = dict(chapter=1, name=old_name, text='Check {{product}}.', scenario='custom')
    with pytest.raises(ValueError, match='generic name'):
        library.save(edit, project_id='A')
    saved = library.save(dict(edit, version_of='early'), project_id='A')
    assert saved['name'] and 'DL-' not in saved['name']
    reviewed = next(item for item in library.manage(1) if item['id'] == saved['id'])
    assert reviewed['history'][0]['name'] == old_name


def test_shared_wording_respects_candidate_scope_and_preserves_local_preference(tmp_path):
    import json

    library = WordingLibrary(tmp_path)
    seed = library.list(1)[0]
    library.change(1, seed['id'], 'prefer')
    pending = 'Check {{product}} against {{specification}}.'
    ChapterPatterns(tmp_path).import_early_purpose(dict(id='early', name='Early', text=pending,
                                                        source_name='Legacy', source_sha256=''))
    before = library.manage(1)
    package = library.export_purpose()
    assert not any(t['text'] == pending for t in package['templates'])
    package['templates'] = [dict(scenario='custom', text=pending),
                            dict(scenario='qualification', text=pending),
                            dict(scenario='custom', text='Check\n{{product}}.'),
                            dict(scenario='custom', text='Check\r{{product}}.'),
                            dict(scenario='custom', text='Bad\ud800'),
                            dict(scenario='all_pass', text='Check {{product}}.')]
    payload = json.dumps(package).encode()
    plan = library.import_purpose(payload)
    assert plan['skipped'] == 1 and len(plan['errors']) == 2
    result = library.import_purpose(payload, token=plan['token'])
    assert result['imported'] == 3
    after = {t['id']: t for t in library.manage(1)}
    assert all(after[t['id']] == t for t in before)
    assert after['early']['status'] == 'candidate'
    assert [t['id'] for t in library.list(1) if t['preferred']] == [seed['id']]


def test_early_purpose_templates_are_searchable_as_sources_without_promotion(tmp_path):
    from backend.infrastructure.files.report_wording_import import WordingImport

    patterns = ChapterPatterns(tmp_path)
    library = WordingLibrary(tmp_path)
    patterns.import_early_purpose(dict(id='early', name='Qualification',
        text='This report summarizes the qualification testing conducted on OldProduct '
             'to assess conformance to AFCI product specification GS-12-2101.',
        source_name='DL-2026-10-002 historical report Rev_A.docx', source_sha256=''))
    active = library.list(1)
    historical, = WordingImport(library).purposes()
    assert historical['project'] == 'DL-2026-10-002' and historical['revision'] == 'A'
    assert 'OldProduct' in historical['original'] and 'OldProduct' not in historical['text']
    assert library.list(1) == active
