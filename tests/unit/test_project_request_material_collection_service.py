from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import pytest

from backend.application.official_project_workspace_service import OfficialWorkspaceRecord
from backend.application.project_request_material_collection_service import (
    ProjectRequestMaterialCollectionConflictError,
    ProjectRequestMaterialCollectionService,
)
from backend.domain import FileAsset, FileAssetType, Project, ProjectStatus
from backend.infrastructure.files.request_material_copy_gateway import (
    RequestMaterialCopyGateway,
)


def test_preview_allows_partial_collection_when_request_email_is_missing(
    tmp_path: Path,
) -> None:
    app_form = _write(tmp_path / "source" / "application.docx", b"form")
    support = _write(tmp_path / "source" / "drawing.pdf", b"drawing")
    unknown = _write(tmp_path / "source" / "inline.png", b"image")
    service = _service(
        tmp_path,
        [
            _asset(
                "form-1",
                FileAssetType.APPLICATION_FORM,
                app_form,
                "application.docx",
                role="selected_application_form",
                sha256=_sha("form"),
            ),
            _asset(
                "support-1",
                FileAssetType.ATTACHMENT,
                support,
                "drawing.pdf",
                role="supporting_attachment",
                sha256=_sha("drawing"),
            ),
            _asset(
                "unknown-1",
                FileAssetType.ATTACHMENT,
                unknown,
                "inline.png",
            ),
        ],
    )

    preview = service.preview("P1")

    assert preview.status == "partial"
    assert "Request email missing" in preview.warnings
    target_areas = [(item.source_asset_id, item.target_area) for item in preview.items]
    assert ("form-1", "submitted_material") in target_areas
    assert ("support-1", "submitted_material") in target_areas
    assert ("unknown-1", "submitted_material") in target_areas
    unknown_item = next(item for item in preview.items if item.source_asset_id == "unknown-1")
    assert unknown_item.review_required is False
    assert unknown_item.action == "copy"
    assert unknown_item.status == "planned"


def test_preview_prefers_current_typed_form_over_historical_selected_role(
    tmp_path: Path,
) -> None:
    first = _write(tmp_path / "source" / "first.docx", b"first")
    second = _write(tmp_path / "source" / "second.docx", b"second")
    service = _service(
        tmp_path,
        [
            _asset(
                "first-form",
                FileAssetType.ATTACHMENT,
                first,
                "first.docx",
                role="selected_application_form",
            ),
            _asset(
                "second-form",
                FileAssetType.APPLICATION_FORM,
                second,
                "second.docx",
                role="selected_application_form",
            ),
        ],
    )

    preview = service.preview("P1")

    submitted = [
        item for item in preview.items if item.target_area == "submitted_material"
    ]
    assert submitted[0].source_asset_id == "second-form"


def test_preview_blocks_multiple_request_email_candidates(tmp_path: Path) -> None:
    app_form = _write(tmp_path / "source" / "application.docx", b"form")
    msg_one = _write(tmp_path / "source" / "request-a.msg", b"mail-a")
    msg_two = _write(tmp_path / "source" / "request-b.msg", b"mail-b")
    service = _service(
        tmp_path,
        [
            _asset("form-1", FileAssetType.APPLICATION_FORM, app_form, "application.docx"),
            _asset(
                "mail-1",
                FileAssetType.ATTACHMENT,
                msg_one,
                "request-a.msg",
                role="email_source",
                sha256=_sha("mail-a"),
            ),
            _asset(
                "mail-2",
                FileAssetType.ATTACHMENT,
                msg_two,
                "request-b.msg",
                role="email_source",
                sha256=_sha("mail-b"),
            ),
        ],
    )

    preview = service.preview("P1")

    assert preview.status == "blocked"
    assert "Multiple request email candidates need review" in preview.blockers


def test_preview_deduplicates_duplicate_request_email_rows(tmp_path: Path) -> None:
    app_form = _write(tmp_path / "source" / "application.docx", b"form")
    request_email = _write(tmp_path / "source" / "request.msg", b"mail")
    service = _service(
        tmp_path,
        [
            _asset("form-1", FileAssetType.APPLICATION_FORM, app_form, "application.docx"),
            _asset(
                "mail-1",
                FileAssetType.ATTACHMENT,
                request_email,
                "request.msg",
                role="email_source",
                sha256=_sha("mail"),
            ),
            _asset(
                "mail-duplicate",
                FileAssetType.ATTACHMENT,
                request_email,
                "request.msg",
                sha256=_sha("mail"),
            ),
        ],
    )

    preview = service.preview("P1")

    email_items = [item for item in preview.items if item.target_area == "official_email"]
    assert len(email_items) == 1
    assert email_items[0].source_asset_id == "mail-1"


def test_collect_copies_request_material_without_deleting_sources(tmp_path: Path) -> None:
    app_form = _write(tmp_path / "source" / "application.docx", b"form")
    request_email = _write(tmp_path / "source" / "request.msg", b"mail")
    support = _write(tmp_path / "source" / "drawing.pdf", b"drawing")
    inline_image = _write(tmp_path / "source" / "inline.png", b"image")
    service = _service(
        tmp_path,
        [
            _asset(
                "form-1",
                FileAssetType.APPLICATION_FORM,
                app_form,
                "application.docx",
                role="selected_application_form",
                sha256=_sha("form"),
            ),
            _asset(
                "mail-1",
                FileAssetType.ATTACHMENT,
                request_email,
                "request.msg",
                role="email_source",
                sha256=_sha("mail"),
            ),
            _asset(
                "support-1",
                FileAssetType.ATTACHMENT,
                support,
                "drawing.pdf",
                role="supporting_attachment",
                sha256=_sha("drawing"),
            ),
            _asset("inline-1", FileAssetType.ATTACHMENT, inline_image, "inline.png"),
        ],
    )

    result = service.collect("P1")

    assert result.status == "collected"
    assert result.local_workspace_path == tmp_path / "DL-001"
    assert result.source_book_path == tmp_path / "DL-001" / "Source Book"
    assert (
        result.official_project_folder_path
        == tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    )
    assert request_email.is_file()
    assert app_form.is_file()
    assert support.is_file()
    assert inline_image.is_file()
    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    assert (official / "E-mail" / "request.msg").read_bytes() == b"mail"
    assert (official / "Submitted Material" / "application.docx").read_bytes() == b"form"
    assert (official / "Submitted Material" / "drawing.pdf").read_bytes() == b"drawing"
    assert (official / "Submitted Material" / "inline.png").read_bytes() == b"image"
    assert not (tmp_path / "DL-001" / "Source Book" / "Request Material").exists()
    assert not result.skipped_paths


def test_confirmed_msg_attachment_is_archived_to_official_email_folder(
    tmp_path: Path,
) -> None:
    app_form = _write(tmp_path / "source" / "application.docx", b"form")
    request_email = _write(tmp_path / "source" / "request.msg", b"mail")
    forwarded_email = _write(tmp_path / "source" / "customer-forward.msg", b"forward")
    support = _write(tmp_path / "source" / "drawing.pdf", b"drawing")
    service = _service(
        tmp_path,
        [
            _asset(
                "form-1",
                FileAssetType.APPLICATION_FORM,
                app_form,
                "application.docx",
                role="selected_application_form",
                sha256=_sha("form"),
            ),
            _asset(
                "mail-1",
                FileAssetType.ATTACHMENT,
                request_email,
                "request.msg",
                role="email_source",
                sha256=_sha("mail"),
            ),
            _asset(
                "forward-1",
                FileAssetType.ATTACHMENT,
                forwarded_email,
                "customer-forward.msg",
                role="supporting_attachment",
                sha256=_sha("forward"),
            ),
            _asset(
                "support-1",
                FileAssetType.ATTACHMENT,
                support,
                "drawing.pdf",
                role="supporting_attachment",
                sha256=_sha("drawing"),
            ),
        ],
    )

    preview = service.preview("P1")

    forward_item = next(
        item
        for item in preview.items
        if item.source_asset_id == "forward-1" and item.target_area == "official_email"
    )
    assert forward_item.target_path.name == "customer-forward.msg"
    assert not any(
        item.source_asset_id == "forward-1" and item.target_area == "submitted_material"
        for item in preview.items
    )

    result = service.collect("P1")

    official = tmp_path / "DL-001" / "DL-001 Connector Qualification test"
    assert result.status == "collected"
    assert (official / "E-mail" / "customer-forward.msg").read_bytes() == b"forward"
    assert not (official / "Submitted Material" / "customer-forward.msg").exists()
    assert (official / "Submitted Material" / "drawing.pdf").read_bytes() == b"drawing"


def test_collect_returns_partial_result_after_file_copy_failure(tmp_path: Path) -> None:
    app_form = _write(tmp_path / "source" / "application.docx", b"form")
    request_email = _write(tmp_path / "source" / "request.msg", b"mail")
    collection_store = _CollectionStore()
    service = _service(
        tmp_path,
        [
            _asset(
                "form-1",
                FileAssetType.APPLICATION_FORM,
                app_form,
                "application.docx",
                role="selected_application_form",
                sha256=_sha("form"),
            ),
            _asset(
                "mail-1",
                FileAssetType.ATTACHMENT,
                request_email,
                "request.msg",
                role="email_source",
                sha256=_sha("mail"),
            ),
        ],
        collection_store=collection_store,
        copy_gateway=_FailAfterFirstCopyGateway(),
    )

    result = service.collect("P1")

    copied_target = (
        tmp_path
        / "DL-001"
        / "DL-001 Connector Qualification test"
        / "E-mail"
        / "request.msg"
    )
    assert result.status == "partial"
    assert copied_target in result.copied_paths
    assert copied_target.is_file()
    assert any("file copy failure" in warning for warning in result.warnings)
    assert collection_store.saved


def test_collect_blocks_existing_target_with_different_content(tmp_path: Path) -> None:
    app_form = _write(tmp_path / "source" / "application.docx", b"form")
    request_email = _write(tmp_path / "source" / "request.msg", b"mail")
    official_target = (
        tmp_path
        / "DL-001"
        / "DL-001 Connector Qualification test"
        / "E-mail"
        / "request.msg"
    )
    _write(official_target, b"different")
    service = _service(
        tmp_path,
        [
            _asset("form-1", FileAssetType.APPLICATION_FORM, app_form, "application.docx"),
            _asset(
                "mail-1",
                FileAssetType.ATTACHMENT,
                request_email,
                "request.msg",
                role="email_source",
                sha256=_sha("mail"),
            ),
        ],
    )

    preview = service.preview("P1")

    assert preview.status == "conflict"
    with pytest.raises(ProjectRequestMaterialCollectionConflictError):
        service.collect("P1")


@pytest.mark.parametrize("problem", ["missing_source", "ambiguous_email", "target_conflict"])
def test_partial_source_opt_in_does_not_relax_ambiguity_or_target_conflicts(tmp_path: Path, problem: str) -> None:
    source = tmp_path / "source" / "missing-application.docx"
    email = _write(tmp_path / "source" / "request.msg", b"request")
    assets = [_asset("form", FileAssetType.APPLICATION_FORM, source, source.name),
              _asset("mail", FileAssetType.ATTACHMENT, email, email.name, role="email_source")]
    if problem == "ambiguous_email":
        other = _write(tmp_path / "source" / "other.msg", b"other")
        assets.append(_asset("other", FileAssetType.ATTACHMENT, other, other.name, role="email_source"))
    service = _service(tmp_path, assets)
    if problem == "target_conflict":
        target = next(item.target_path for item in service.preview("P1").items if item.source_asset_id == "mail")
        _write(target, b"operator content")
    with pytest.raises(ProjectRequestMaterialCollectionConflictError):
        service.collect("P1")  # The existing direct API remains strict.
    with pytest.raises(ProjectRequestMaterialCollectionConflictError):
        service.collect("P1", allow_missing_sources=True)  # Recovery is mandatory.
    preview = service.preview("P1", allow_missing_sources=True)
    if problem == "missing_source":
        assert preview.status == "partial"
        assert any(item.status == "missing_source" for item in preview.items)
    else:
        assert preview.status in {"blocked", "conflict"}
        with pytest.raises(ProjectRequestMaterialCollectionConflictError):
            service.collect("P1", recovery=object(), allow_missing_sources=True)


def test_preview_accepts_written_back_application_form_in_submitted_material(
    tmp_path: Path,
) -> None:
    app_form = _write(tmp_path / "source" / "application.docx", b"form")
    submitted_target = (
        tmp_path
        / "DL-001"
        / "DL-001 Connector Qualification test"
        / "Submitted Material"
        / "application.docx"
    )
    _write(submitted_target, b"form after connlab write-back")
    service = _service(
        tmp_path,
        [
            _asset(
                "form-1",
                FileAssetType.APPLICATION_FORM,
                app_form,
                "application.docx",
                role="selected_application_form",
                sha256=_sha("form"),
            ),
        ],
    )

    preview = service.preview("P1")

    submitted_item = next(
        item
        for item in preview.items
        if item.source_asset_id == "form-1" and item.target_area == "submitted_material"
    )
    assert submitted_item.action == "already_present"
    assert submitted_item.status == "already_present"
    assert "write-back" in submitted_item.message



def test_changed_registered_form_is_not_copied_as_current_intake_evidence(tmp_path):
    source = _write(tmp_path / "source" / "application.docx", b"changed after registration")
    service = _service(tmp_path, [
        _asset("form", FileAssetType.APPLICATION_FORM, source, source.name, sha256=_sha("original")),
    ])
    preview = service.preview("P1")
    assert preview.items[0].status == "missing_source"
    assert "inaccessible or changed" in preview.items[0].message
    with pytest.raises(ProjectRequestMaterialCollectionConflictError):
        service.collect("P1")
    assert not preview.items[0].target_path.exists()
    assert source.read_bytes() == b"changed after registration"


def test_two_typed_intake_sources_require_review(tmp_path):
    source_a = _write(tmp_path / "source" / "first.docx", b"first")
    source_b = _write(tmp_path / "source" / "second.docx", b"second")
    service = _service(tmp_path, [
        _asset("A", FileAssetType.APPLICATION_FORM, source_a, source_a.name),
        _asset("B", FileAssetType.APPLICATION_FORM, source_b, source_b.name),
    ])
    preview = service.preview("P1")
    assert any("Multiple selected Application Form" in issue for issue in preview.blockers)
    assert not preview.items


def test_rebuild_ignores_old_targets_only_inside_replaced_folder(tmp_path: Path) -> None:
    source = _write(tmp_path / "source" / "application.docx", b"form")
    service = _service(tmp_path, [_asset("form", FileAssetType.APPLICATION_FORM, source, "application.docx")])
    initial = service.preview("P1")
    submitted = next(item for item in initial.items if item.target_area == "submitted_material")
    _write(submitted.target_path, b"operator edits")
    assert next(item for item in service.preview("P1").items
                if item.target_area == "submitted_material").action != "copy"
    rebuilt = service.preview("P1", rebuilding=True)
    assert next(item for item in rebuilt.items
                if item.target_area == "submitted_material").action == "copy"
    assert submitted.target_path.read_bytes() == b"operator edits"
    assert source.read_bytes() == b"form"


def _write(path: Path, content: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_basic_archive_skips_individual_target_conflict_and_missing_source(tmp_path):
    from backend.infrastructure.files.generation_journal import GenerationJournal
    good = _write(tmp_path / "sources" / "good.pdf", b"good")
    blocked = _write(tmp_path / "sources" / "blocked.pdf", b"blocked")
    missing = tmp_path / "sources" / "missing.pdf"
    service = _service(tmp_path, [
        _asset("good", FileAssetType.ATTACHMENT, good, "good.pdf", role="supporting_attachment"),
        _asset("blocked", FileAssetType.ATTACHMENT, blocked, "blocked.pdf", role="supporting_attachment"),
        _asset("missing", FileAssetType.ATTACHMENT, missing, "missing.pdf", role="supporting_attachment"),
    ])
    folder = service._workspaces.get_by_project("P1").official_folder_path
    (folder / "Submitted Material" / "blocked.pdf").mkdir()
    journal = GenerationJournal(tmp_path / "journal")
    state = journal.create("P1", None, "context")
    issues = service.collect_available("P1", journal, state, lambda: None)
    assert (folder / "Submitted Material" / "good.pdf").read_bytes() == b"good"
    assert (folder / "Submitted Material" / "blocked.pdf").is_dir()
    assert any("blocked.pdf" in message for message in issues)
    assert any("missing.pdf" in message for message in issues)


@pytest.mark.parametrize("target_changed", [False, True])
def test_basic_material_resume_handles_frozen_intent_before_missing_source(tmp_path, monkeypatch, target_changed):
    from backend.infrastructure.files.basic_project_workspace_publisher import BasicProjectWorkspaceJournal, BasicMaterialPublisher
    source = _write(tmp_path / "sources" / "retained.pdf", b"approved original")
    service = _service(tmp_path, [_asset("material", FileAssetType.ATTACHMENT, source, "retained.pdf", role="supporting_attachment")])
    folder = service._workspaces.get_by_project("P1").official_folder_path / "Submitted Material"
    journal = BasicProjectWorkspaceJournal(tmp_path / "journal")
    state = journal.create("P1", None, "context")
    original_publish = BasicMaterialPublisher._publish
    monkeypatch.setattr(BasicMaterialPublisher, "_publish", lambda *_: (_ for _ in ()).throw(KeyboardInterrupt("process stopped after intent")))
    with pytest.raises(KeyboardInterrupt):
        service.collect_available("P1", journal, state, lambda: None)
    source.unlink()
    target = folder / "retained.pdf"
    if target_changed:
        target.write_bytes(b"operator changed target")
    monkeypatch.setattr(BasicMaterialPublisher, "_publish", original_publish)
    fresh_journal = BasicProjectWorkspaceJournal(journal.root)
    fresh_state = fresh_journal.read("P1")
    if target_changed:
        with pytest.raises(ValueError, match="changed"):
            service.collect_available("P1", fresh_journal, fresh_state, lambda: None)
        assert target.read_bytes() == b"operator changed target"
    else:
        issues = service.collect_available("P1", fresh_journal, fresh_state, lambda: None)
        assert target.read_bytes() == b"approved original"
        assert not list(folder.glob(".connlab-*"))
        assert any("missing" in item for item in issues)


def _sha(label: str) -> str:
    return sha256(label.encode()).hexdigest()


def _asset(
    asset_id: str,
    asset_type: FileAssetType,
    path: Path,
    original_name: str,
    *,
    role: str | None = None,
    sha256: str | None = None,
) -> FileAsset:
    return FileAsset(
        asset_id=asset_id,
        project_id="P1",
        asset_type=asset_type,
        path=path,
        original_name=original_name,
        source_role=role,
        sha256=sha256,
    )


def _service(
    tmp_path: Path,
    assets: list[FileAsset],
    *,
    collection_store: "_CollectionStore | None" = None,
    copy_gateway=None,
) -> ProjectRequestMaterialCollectionService:
    local_folder = tmp_path / "DL-001"
    source_book = local_folder / "Source Book"
    official = local_folder / "DL-001 Connector Qualification test"
    source_book.mkdir(parents=True, exist_ok=True)
    (official / "E-mail").mkdir(parents=True, exist_ok=True)
    (official / "Submitted Material").mkdir(parents=True, exist_ok=True)
    return ProjectRequestMaterialCollectionService(
        project_repository=_ProjectStore(),
        workspace_repository=_WorkspaceStore(
            OfficialWorkspaceRecord(
                workspace_id="workspace-1",
                project_id="P1",
                dl_number="DL-001",
                local_workspace_path=local_folder,
                source_book_path=source_book,
                official_folder_path=official,
                manifest_path=local_folder / ".connlab" / "manifest.json",
                template_source_path=tmp_path / "template",
                created_at="2026-06-13T00:00:00+00:00",
            )
        ),
        file_asset_repository=_FileAssetStore(assets),
        collection_repository=collection_store or _CollectionStore(),
        copy_gateway=copy_gateway or RequestMaterialCopyGateway(),
    )


class _ProjectStore:
    def get(self, project_id: str) -> Project | None:
        return Project(
            project_id=project_id,
            project_no="DL-001",
            product_name="Connector",
            requestor="White",
            status=ProjectStatus.FOLDER_CREATED,
        )


class _WorkspaceStore:
    def __init__(self, record: OfficialWorkspaceRecord | None) -> None:
        self.record = record

    def get_by_project(self, project_id: str) -> OfficialWorkspaceRecord | None:
        return self.record if self.record and self.record.project_id == project_id else None


class _FileAssetStore:
    def __init__(self, assets: list[FileAsset]) -> None:
        self.assets = assets

    def list_by_project(self, project_id: str) -> list[FileAsset]:
        return [asset for asset in self.assets if asset.project_id == project_id]


class _CollectionStore:
    def __init__(self) -> None:
        self.saved = []

    def save_collection(self, collection, items):
        self.saved.append((collection, items))
        return collection

    def latest_by_project(self, project_id: str):
        return self.saved[-1][0] if self.saved else None

    def list_items(self, collection_id: str):
        for collection, items in reversed(self.saved):
            if collection.collection_id == collection_id:
                return items
        return tuple()


class _FailAfterFirstCopyGateway:
    def copy_items(self, *, items, staging_root: Path):
        copied = []
        for index, item in enumerate(items):
            if index == 0:
                item.target_path.parent.mkdir(parents=True, exist_ok=True)
                item.target_path.write_bytes(item.source_path.read_bytes())
                copied.append(item.target_path)
                continue
            raise OSError("target locked")
        return tuple(copied)
