"""Read the current report, draft basis and proposal without sharing mutable results."""
from io import BytesIO
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from backend.infrastructure.office.office_protected_document_gateway import (
    ProtectedWordPackageGateway, WordPackageProtectionState,
)
from backend.infrastructure.office.report_authoring import worksheet_writer
from backend.infrastructure.office.report_authoring.word_projection import LastWordProjection
from backend.infrastructure.office.report_authoring.worksheet_writer import read_worksheet, write_worksheet
from tests.unit.report_authoring.test_r1_word import _book, _bytes, _row


def test_alternating_versions_reuse_only_identical_read_projections(monkeypatch):
    doc = _book()
    doc.tables[1].cell(2, 2).text = 'Original condition'
    basis = _bytes(doc)
    doc.tables[1].cell(2, 2).text = 'Current condition'
    current = _bytes(doc)
    proposed = write_worksheet(current, [_row(result='New observation')])
    project = Mock(wraps=worksheet_writer.step_context)
    monkeypatch.setattr(worksheet_writer, 'step_context', project)
    for _ in range(3):
        for content, condition, result in (
            (current, 'Current condition', ''), (basis, 'Original condition', ''),
            (proposed, 'Current condition', 'New observation'),
        ):
            groups, facts = read_worksheet(content)
            assert facts['1', '2(b)']['condition'] == condition
            assert groups[0]['rows'][2][4] == result
            groups[0]['rows'][2][4] = 'Unsaved edit'
            facts['1', '2(b)']['condition'] = 'Unsaved condition'
    assert project.call_count <= 3


def test_plain_readback_stays_in_memory_and_still_checks_each_package(monkeypatch):
    def unexpected_copy(*args):
        pytest.fail('Plain DOCX verification should not stage a temporary document.')

    monkeypatch.setattr(ProtectedWordPackageGateway, 'readable_copy', unexpected_copy)
    source = _bytes(_book())
    result = write_worksheet(source, [_row()])
    assert read_worksheet(result)[0][0]['rows'][2][4:] == ['No damage', 'Pass']
    signed = BytesIO(source)
    with ZipFile(signed, 'a') as archive:
        archive.writestr('_xmlsignatures/sig1.xml', b'<signature/>')
    assert read_worksheet(signed.getvalue()) == read_worksheet(source)
    with pytest.raises(ValueError, match='signed'):
        write_worksheet(signed.getvalue(), [_row()])
    with pytest.raises(ValueError):
        read_worksheet(source[:-22])


def test_decrypted_results_do_not_populate_plain_read_projections(tmp_path, monkeypatch):
    doc = _book()
    doc.tables[1].cell(2, 2).text = 'Private condition'
    source = tmp_path / 'protected.docx'
    doc.save(source)
    plain = source.read_bytes()
    ProtectedWordPackageGateway().restore_password_protection(source, WordPackageProtectionState(True))
    encrypted = source.read_bytes()
    assert not encrypted.startswith(b'PK')
    private = read_worksheet(encrypted)

    project = Mock(wraps=worksheet_writer.step_context)
    monkeypatch.setattr(worksheet_writer, 'step_context', project)
    assert read_worksheet(plain) == private
    assert read_worksheet(encrypted) == private
    assert project.call_count == 2


def test_default_reader_and_combined_source_limit_stay_bounded():
    for reader, other in ((LastWordProjection(), b'second'),
                          (LastWordProjection(capacity=3), bytes(8 * 1024 * 1024))):
        assert reader.read(b'first', lambda: 1) == 1
        assert reader.read(other, lambda: 2) == 2
        assert reader.read(b'first', lambda: 3) == 3
