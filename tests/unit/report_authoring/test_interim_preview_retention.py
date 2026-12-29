from dataclasses import asdict
from hashlib import sha256
import os
from pathlib import Path
import stat
from types import SimpleNamespace

import pytest

from backend.application.report_authoring import interim_output
from backend.domain.report_authoring import ReportAuthoringConflict, ReportSource
from backend.infrastructure.files.report_authoring_assets import INTERIM_REVIEW_PREFIX, ReportAuthoringAssets
from backend.infrastructure.files import report_authoring_assets


def test_read_only_word_previews_expire_across_instances_without_removing_unknown_files(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(report_authoring_assets, 'open_associated_file', lambda path: opened.append(Path(path)))
    assets = ReportAuthoringAssets(tmp_path / 'assets')

    def preview(label, adapter=assets):
        data = label.encode()
        source = ReportSource(label, 'original', 'E-3707.docx', sha256(data).hexdigest(), len(data), '')
        adapter.open_preview('P1', source, data)
        return opened[-1]

    closed, in_word, edited = (preview(label) for label in ('first', 'open in Word', 'edited preview'))
    old_directory = tmp_path / 'tmp' / 'report-preview'
    old_directory.mkdir()
    unknown = old_directory / 'do not delete.docx'
    unknown.write_bytes(b'older unverified material')
    in_word.with_name('~$E-3707.docx').write_bytes(b'Office owner file')
    edited.chmod(stat.S_IREAD | stat.S_IWRITE)
    edited.write_bytes(b'Unrecognized manual content')
    for item in (closed, in_word, edited):
        os.utime(item.parent, (1, 1))

    restarted = ReportAuthoringAssets(assets.root)
    later = preview('new version', restarted)
    assert not closed.exists()
    assert in_word.read_bytes() == b'open in Word'
    assert edited.read_bytes() == b'Unrecognized manual content'
    assert unknown.read_bytes() == b'older unverified material'
    assert preview('new version', restarted) == later
    assert not later.stat().st_mode & stat.S_IWRITE
    assert not list(assets.root.rglob('*.docx'))


def test_failed_word_preview_staging_removes_candidate(tmp_path, monkeypatch):
    assets = ReportAuthoringAssets(tmp_path / 'assets')
    data = b'isolated report bytes'
    source = ReportSource('template', 'original', 'E-3707.docx', sha256(data).hexdigest(), len(data), '')
    write = Path.write_bytes

    def fail_after_writing(path, content):
        write(path, content)
        raise OSError('Injected temporary write failure')

    monkeypatch.setattr(Path, 'write_bytes', fail_after_writing)
    monkeypatch.setattr(report_authoring_assets, 'open_associated_file', lambda _: pytest.fail('Opened a failed preview'))
    with pytest.raises(OSError, match='Injected temporary write failure'):
        assets.open_preview('P1', source, data)
    assert not list(tmp_path.rglob('*.docx'))


def test_structured_interim_preview_packages_remain_temporary_until_confirmation(tmp_path, monkeypatch):
    assets = ReportAuthoringAssets(tmp_path / 'assets')
    project = 'isolated-interim'
    sources = []
    for role in ('internal', 'customer'):
        data = f'{role} fixture document'.encode()
        source = ReportSource(role, 'original', role + '.docx', sha256(data).hexdigest(), len(data), '')
        sources.append({'artifact': asdict(source)})
        assets.retain(project, source, data)
    durable_before = {path.name for path in assets.root.rglob('*.docx')}
    service = SimpleNamespace(assets=assets, document_review=SimpleNamespace(_ancestors=lambda *_: ()))
    state = SimpleNamespace(project_id=project, revision=3, delivery=None, live={'document_content': {'schema': 1}})
    marked = lambda data, *_: data + b' marked Interim'
    monkeypatch.setattr(interim_output, '_mark_document', marked)
    names = dict(items=[dict(role=role, target=str(tmp_path / f'{role}_Interim.docx'))
                        for role in ('internal', 'customer')])
    token = interim_output.prepare_interim_preview(service, state, *sources, names, 'scope', 'basis', [])
    pair = interim_output.retained_interim_preview(assets, project, state.revision, token, basis_sha256='basis')
    assert {role: assets.read(project, source) for role, source in pair.items()} == {
        'internal': b'internal fixture document marked Interim',
        'customer': b'customer fixture document marked Interim',
    }
    assert {path.name for path in assets.root.rglob('*.docx')} == durable_before
    assets.forget_reference_review(project, INTERIM_REVIEW_PREFIX + token)
    with pytest.raises(ReportAuthoringConflict, match='preview is unavailable'):
        interim_output.retained_interim_preview(assets, project, state.revision, token, basis_sha256='basis')
