"""The customer converter must use the current plan and the saved Chapter 6 facts."""
from io import BytesIO
from zipfile import ZipFile

from docx import Document
import pytest

from backend.api import dependencies
from tests.integration.test_current_applicability import applicability
from tests.integration.test_current_execution_output import cells
from tests.integration.test_current_matrix_sequence import check_document, edit_size, preview
from tests.integration.test_current_matrix_workspace import (
    DRAFTS, TESTED, _stored, command, edit, edit_method, editor, enter, ok, publish, render,
    snapshot, swap_temperature, target, workspace,
)
from tests.integration.test_live_report import BASE
from tests.integration.test_live_report_delivery import customer_request
from tests.integration.test_report_authoring_api import docx_bytes


@pytest.fixture
def conversions(workspace, monkeypatch):
    documents = []
    (workspace['settings'].templates_dir / 'E-4515 Customer Report.docx').write_bytes(docx_bytes())

    class Converter:
        def generate_customer_report(self, *, source_path, template_path, output_path, lineage_sha256):
            documents.append(source_path.read_bytes())
            output_path.write_bytes(documents[-1])

    monkeypatch.setattr(dependencies, 'CustomerReportDocumentGateway', Converter)
    return documents


def test_current_customer_input_after_plan_reorder(workspace, render, conversions):
    client = workspace['client']
    edit_size(client, '5 pcs')
    edit_method(client, enter(client))
    assert _stored(workspace).live['current_workspace']
    plan = snapshot(workspace['factory'])
    for i in (1, 2, 3):
        ok(client.post(TESTED, json=command(i - 1, **target(plan, i), current_execution=True)))
    ok(client.post(DRAFTS, json=edit(**target(plan, 3), result='20', observation='', comment='', current_execution=True)))
    publish(client, swap_temperature)
    state = enter(client)
    ok(preview(workspace))
    check_document(Document(BytesIO(render.docs[-1])), True)
    request = dict(**customer_request(state), select_samples=True)
    review = ok(client.post(BASE + '/customer/inspect', json=request))
    saved = ok(client.post(BASE + '/customer/generate', json=dict(
        **request, customer_decisions=review['decisions'],
        customer_destination_token=review['customer_destination']['token'])))
    assert saved['customer_outputs'][-1]['status'] == 'needs_review'
    check_document(Document(BytesIO(conversions[-1])), True)


def test_customer_checks_each_execution_detail_and_rejects_an_earlier_review(workspace, conversions, render):
    from tests.integration.test_current_execution import mark
    from tests.integration.test_report_execution_details import DETAILS, read, save, seven, tables

    client = workspace['client']
    state = enter(client)
    matrix = snapshot(workspace['factory'])
    for n in (1, 2):
        mark(client, n - 1, target(matrix, n))
    plan = read(client)
    children = seven()
    assert plan['groups'][0]['steps'][2]['condition'] == '450 A'
    children[1].update(condition='450A', result='35°C @450A', comment='Pass')
    ok(client.post(DETAILS, json=save(plan, children)))
    request = dict(**customer_request(state), select_samples=True)
    assert client.post(BASE + '/customer/inspect', json=request).status_code == 409
    assert client.post(BASE + '/customer/generate', json=request).status_code == 409
    children[1].update(customer_exemption='Private waiver for 35 degrees')
    ok(client.post(DETAILS, json=save(plan, children, 1)))
    reviewed = ok(client.post(BASE + '/customer/inspect', json=request))
    children[0].update(exclusion_reason='Private stage exclusion')
    ok(client.post(DETAILS, json=save(plan, children, 2)))
    stale = dict(**request, customer_decisions=reviewed['decisions'],
                 customer_destination_token=reviewed['customer_destination']['token'])
    assert client.post(BASE + '/customer/generate', json=stale).status_code == 409
    assert not conversions
    assert not ok(preview(workspace))['working_copy']
    ok(client.post(BASE + '/customer/generate', json=customer_request(enter(client))))
    assert tables(conversions[-1]) == tables(render.docs[-1])
    rows, = tables(conversions[-1])
    assert [r[0] for r in rows] == ['1', '2', '3-1', '3-2', '3-3']
    assert [r[4:] for r in rows[2:]] == [['', 'N/A'], ['35°C @450A', 'Pass'], ['Details see Table 2', 'Ref.']]
    with ZipFile(BytesIO(conversions[-1])) as package:
        for part in package.namelist():
            data = package.read(part)
            assert b'Private waiver' not in data and b'Private stage exclusion' not in data
            assert children[0]['detail_id'].encode() not in data


def test_working_copy_cannot_be_converted_for_customer(workspace, conversions):
    client = workspace['client']
    request = customer_request(enter(client))
    assert client.post(BASE + '/customer/inspect', json=request).status_code == 409
    outcome = client.post(BASE + '/customer/generate', json=request)
    assert outcome.status_code == 409
    assert not conversions


def test_temperature_conflict_cannot_bypass_working_copy_rule_for_customer(workspace, conversions):
    client = workspace['client']
    request = customer_request(enter(client))
    plan = snapshot(workspace['factory'])
    for i in (1, 2, 3):
        ok(client.post(TESTED, json=command(i - 1, **target(plan, i), current_execution=True)))
    fields = dict(**target(plan, 3), result='35', comment='Pass', observation='', current_execution=True)
    ok(client.post(DRAFTS, json=edit(**fields, comment_edited=True)))
    assert client.post(BASE + '/customer/generate', json=request).status_code == 409
    assert not conversions
    ok(client.post(DRAFTS, json=edit(1, **fields, customer_exemption='Customer waiver W-5')))
    ok(client.post(BASE + '/customer/generate', json=request))
    assert cells(conversions[-1])[-1] == ['35', 'Pass']
    with ZipFile(BytesIO(conversions[-1])) as package:
        assert b'Customer waiver W-5' not in package.read('word/document.xml')


def test_customer_review_is_bound_to_current_cells_and_excludes_private_text(workspace, conversions):
    client = workspace['client']
    state = enter(client)
    plan = snapshot(workspace['factory'])
    ok(client.post(DRAFTS, json=applicability(target(plan, 1))))
    for n, i in enumerate((2, 3)):
        ok(client.post(TESTED, json=command(n, **target(plan, i), current_execution=True)))
    temp = target(plan, 3)
    ok(client.post(DRAFTS, json=edit(**temp, result='20', comment='', observation='Private observation',
                                     current_execution=True)))
    request = dict(**customer_request(state), select_samples=True)
    review = ok(client.post(BASE + '/customer/inspect', json=request))
    ok(client.post(DRAFTS, json=edit(1, **temp, result='21', comment='Pass', observation='Private observation',
                                     current_execution=True)))
    stale = dict(**request, customer_decisions=review['decisions'],
                 customer_destination_token=review['customer_destination']['token'])
    assert client.post(BASE + '/customer/generate', json=stale).status_code == 409
    assert not conversions
    current = ok(client.post(BASE + '/customer/generate', json=customer_request(enter(client))))
    assert current['customer_outputs'][-1]['status'] == 'needs_review'
    assert cells(conversions[-1]) == [['', 'N/A'], ['No detriment', 'Pass'], ['21', 'Pass']]
    with ZipFile(BytesIO(conversions[-1])) as package:
        for part in package.namelist():
            data = package.read(part)
            assert b'Private observation' not in data
            assert b'Customer scope, internal only' not in data


@pytest.mark.parametrize('interrupted', [False, True])
def test_customer_copy_cannot_be_reused_after_a_result_change(workspace, conversions, monkeypatch, interrupted):
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import Session

    client, folder = workspace['client'], workspace['folder']
    plan = snapshot(workspace['factory'])
    request = customer_request(enter(client))
    for i in (1, 2, 3):
        ok(client.post(TESTED, json=command(i - 1, **target(plan, i), current_execution=True)))
    temp = target(plan, 3)
    ok(client.post(DRAFTS, json=edit(**temp, result='20', observation='', comment='', current_execution=True)))
    generate = BASE + '/customer/generate'
    if interrupted:
        commit = Session.commit

        def interrupt(session):
            if list(folder.glob('*.docx')):
                raise SQLAlchemyError('Interrupted after installation')
            return commit(session)

        with monkeypatch.context() as scope:
            scope.setattr(Session, 'commit', interrupt)
            failed = client.post(generate, json=request)
            assert failed.status_code == 409 and 'installed' in failed.text
    else:
        saved = ok(client.post(generate, json=request))
        assert ok(client.post(generate, json=request))['revision'] == saved['revision']
    path, = folder.glob('*.docx')
    identity = path.read_bytes(), path.stat().st_ino
    ok(client.post(DRAFTS, json=edit(1, **temp, result='35', observation='', comment='Pass',
                                     comment_edited=True, current_execution=True)))
    stale = client.post(generate, json=request)
    assert stale.status_code == 409 and 'results changed' in stale.text
    if not interrupted:
        customer = saved['customer_outputs'][-1]
        check = dict(expected_revision=saved['revision'], output_id=customer['output_id'],
                     output_sha256=customer['artifact']['sha256'])
        assert client.post(BASE + '/customer/check', json=check).status_code == 409
    assert (path.read_bytes(), path.stat().st_ino) == identity
    assert len(conversions) == 1
