from __future__ import annotations

from pathlib import Path

import pytest

from backend.application.test_record_template_resource import (
    TestRecordTemplateResourceError,
    resolve_test_record_template_path,
)
from backend.domain import (
    ExternalResource,
    ExternalResourceType,
    ExternalResourceValidationStatus,
)


def test_resolves_test_record_template_from_settings_template_folder(
    tmp_path: Path,
) -> None:
    template_folder = tmp_path / "settings-template-folder"
    template_folder.mkdir()
    template = template_folder / "FDQF-E-036 Test Record Template-Even.docx"
    template.write_bytes(b"template")

    resolved = resolve_test_record_template_path(_Store(_resource(template_folder)))

    assert resolved == template


def test_missing_settings_template_folder_resource_is_blocked() -> None:
    with pytest.raises(
        TestRecordTemplateResourceError,
        match="managed Template folder is not registered",
    ):
        resolve_test_record_template_path(_Store(None))


def test_missing_test_record_template_in_settings_folder_is_blocked(
    tmp_path: Path,
) -> None:
    template_folder = tmp_path / "settings-template-folder"
    template_folder.mkdir()

    with pytest.raises(
        TestRecordTemplateResourceError,
        match="Test Record template not found",
    ) as caught:
        resolve_test_record_template_path(_Store(_resource(template_folder)))
    assert str(template_folder) in str(caught.value)


def test_ambiguous_managed_folder_reports_each_name_and_folder(tmp_path: Path) -> None:
    names = ("FDQF-E-036 Test Record-A.docx", "FDQF-E-036 Test Record-B.docx")
    for name in names:
        (tmp_path / name).touch()
    with pytest.raises(TestRecordTemplateResourceError, match="Multiple") as caught:
        resolve_test_record_template_path(_Store(_resource(tmp_path)))
    assert all(name in str(caught.value) for name in (*names, str(tmp_path)))


def test_inactive_template_folder_is_identified_even_if_file_exists(tmp_path: Path) -> None:
    (tmp_path / "FDQF-E-036 Test Record.docx").touch()
    with pytest.raises(TestRecordTemplateResourceError, match="inactive") as caught:
        resolve_test_record_template_path(_Store(_resource(tmp_path, active=False)))
    assert str(tmp_path) in str(caught.value)


class _Store:
    def __init__(self, resource: ExternalResource | None) -> None:
        self._resource = resource

    def get_by_type(
        self,
        resource_type: ExternalResourceType,
    ) -> ExternalResource | None:
        if resource_type is ExternalResourceType.PROJECT_FOLDER_TEMPLATE:
            return self._resource
        return None


def _resource(path: Path, *, active: bool = True) -> ExternalResource:
    return ExternalResource(
        resource_id="resource-1",
        resource_type=ExternalResourceType.PROJECT_FOLDER_TEMPLATE,
        path=path,
        active=active,
        validation_status=ExternalResourceValidationStatus.VALID,
    )
