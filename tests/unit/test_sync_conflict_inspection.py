"""Workstation viewing of an already resolved sync conflict must never launch arbitrary files."""
from pathlib import Path

import pytest

from backend.infrastructure.files import sync_conflict_inspection as inspection


@pytest.mark.parametrize("name", ["request.pdf", "REQUEST.PPTX", "report.docx", "readings.xlsx"])
def test_view_supported_conflict_document_uses_the_selected_file(tmp_path, monkeypatch, name):
    document = tmp_path / name
    document.write_bytes(b"fixture")
    opened = []
    monkeypatch.setattr(inspection, "open_document", opened.append)
    inspection.open_sync_conflict_target(document, "public_file")
    assert opened == [document]


@pytest.mark.parametrize("name", ["message.url", "report.pdf.exe", "link.lnk", "record.xlsm"])
def test_other_file_types_open_their_parent_only(tmp_path, monkeypatch, name):
    file = tmp_path / name
    file.write_bytes(b"fixture")
    folders = []
    monkeypatch.setattr(inspection, "open_explorer_folder", lambda path, **kwargs: folders.append(Path(path)))
    monkeypatch.setattr(inspection, "open_document", lambda path: pytest.fail("file was launched"))
    message = inspection.open_sync_conflict_target(file, "local_file")
    assert folders == [tmp_path]
    assert "所在目录" in message


def test_view_a_missing_items_parent_requires_an_existing_directory(tmp_path, monkeypatch):
    folder = tmp_path / "Submitted Material"
    folder.mkdir()
    opened = []
    monkeypatch.setattr(inspection, "open_explorer_folder", lambda path, **kwargs: opened.append(Path(path)))
    assert inspection.open_sync_conflict_target(folder, "public_parent")
    assert opened == [folder]
    bogus = tmp_path / "formerly a folder.pdf"
    bogus.write_bytes(b"fixture")
    with pytest.raises(ValueError):
        inspection.open_sync_conflict_target(bogus, "public_parent")
    with pytest.raises(ValueError):
        inspection.open_sync_conflict_target(folder, "public_file")
    assert opened == [folder]
