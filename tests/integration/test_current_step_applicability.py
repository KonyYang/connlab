"""Read the same applicability after Matrix publication through each daily workflow."""
from backend.api.dependencies import get_settings
from backend.api.main import app
from backend.api.routes_local_identity import get_profile_service
from tests.fixtures.worksheet_history import seed_signed
from tests.integration.test_current_matrix_steps import editor, ok, publish, reorder, snapshot, target
from tests.integration.test_worksheet_drafts import DRAFTS, PLAN, confirm, edit
from tests.integration.test_worksheet_tested import TESTED, command


def _reopen(client, current, *, excluded, review_evidence=False):
    params = {'matrix_id': current['matrix_id']}
    report = ok(client.get(TESTED, params=params))
    workspace = ok(client.get('/api/projects/P1/group-completion'))
    project = next(p for p in ok(client.get('/api/projects/registry')) if p['project_id'] == 'P1')
    group, = workspace['groups']
    expected = len(excluded), 3 - len(excluded), 0
    for counts in (report['group_counts'][current['group_id']], group['summary'],
                   workspace['summary'], project['test_progress']):
        assert (counts['not_applicable'], counts['applicable'], counts['tested']) == expected
    assert {r['step_token'] for r in report['rows'] if r['restriction'] == 'not_applicable'} == excluded
    step, = [r for r in group['steps'] if r['step_token'] == current['step_token']]
    progress, = [r for r in report['rows'] if r['step_token'] == current['step_token']]
    assert step['row_id'] == progress['row_id'] == current['row_id']
    assert step['restriction'] == progress['restriction']
    assert step['not_applicable'] == (current['step_token'] in excluded), step['reasons']
    assert step['review_required'] == step['evidence_review_required'] == review_evidence
    for counts in (group['summary'], workspace['summary'], project['test_progress']):
        assert counts['review_required'] == counts['pending_review'] == 0
    drafts = ok(client.get(PLAN + '/check', params=params))['drafts']['rows']
    draft, = [r for r in drafts if r['step_token'] == current['step_token']]
    assert (draft['row_id'], draft['step_token']) == (current['row_id'], current['step_token'])
    assert draft['decision'] is None and step['decision'] is None
    assert not (step['verified_pass'] or step['verified_fail'] or step['linked'])
    return step, draft


def test_confirmed_exclusion_follows_only_its_step_until_edited(editor):
    client, factory = editor
    get_profile_service(app.dependency_overrides[get_settings]()).save('Engineer')
    first = target(snapshot(factory), 1)
    reason = 'Excluded by customer scope'
    seed_signed({'client': editor[0], 'factory': editor[1]}, confirm(**first, outcome='not_applicable',
                                        result='', comment='N/A', observation=reason))
    for number in (2, 1):
        publish(client, reorder)
        current = target(snapshot(factory), number)
        step, draft = _reopen(client, current, excluded={str(number)})
        assert not step['reasons'] and not step['eligible']
        assert draft['excluded_from_execution'] and draft['observation'] == reason
        assert draft['comment'] == 'N/A'
        assert client.post(TESTED, json=command(0, **current)).status_code == 409

    ok(client.post(DRAFTS, json=edit(draft['version'], **current, result='', comment='', observation='')))
    for number in (1, 2):
        if number == 2:
            publish(client, reorder)
        current = target(snapshot(factory), number)
        step, draft = _reopen(client, current, excluded=set())
        assert step['eligible'] and not draft.get('excluded_from_execution')
    ok(client.post(TESTED, json=command(0, **current)))


def test_unconfirmed_na_text_never_excludes_a_reordered_step(editor):
    client, factory = editor
    first = target(snapshot(factory), 1)
    ok(client.post(DRAFTS, json=edit(**first, result='', comment='N/A', observation='')))
    publish(client, reorder)
    step, draft = _reopen(client, target(snapshot(factory), 2), excluded=set(), review_evidence=True)
    assert step['eligible'] and any('N/A' in reason for reason in step['reasons'])
    assert draft['comment'] == 'N/A' and not draft.get('excluded_from_execution')


def test_current_exclusion_and_inherited_exclusion_can_coexist(editor):
    client, factory = editor
    get_profile_service(app.dependency_overrides[get_settings]()).save('Engineer')

    def exclude_first(reason):
        first = target(snapshot(factory), 1)
        seed_signed({'client': editor[0], 'factory': editor[1]}, confirm(**first, outcome='not_applicable',
                                            result='N/A', comment='', observation=reason))

    exclude_first('First scope exception')
    publish(client, reorder)
    exclude_first('Second scope exception')
    _, carried = _reopen(client, target(snapshot(factory), 2), excluded={'1', '2'})
    assert carried['observation'] == 'First scope exception'
