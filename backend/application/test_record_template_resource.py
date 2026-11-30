"""Resolve Test Record templates from configured external resources."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from backend.application.generation_template_names import matching_generation_templates

from backend.domain import ExternalResource, ExternalResourceType


class TestRecordTemplateResourceError(ValueError):
    """Raised when the Test Record template cannot be resolved."""

    __test__ = False


class TestRecordTemplateResourceStore(Protocol):
    """Repository behavior required to resolve the Test Record template."""

    def get_by_type(
        self,
        resource_type: ExternalResourceType,
    ) -> ExternalResource | None:
        """Return a registered resource by type."""


def resolve_test_record_template_path(
    resource_store: TestRecordTemplateResourceStore,
) -> Path:
    """Find the Test Record template in the active managed Template folder."""
    resource = resource_store.get_by_type(ExternalResourceType.PROJECT_FOLDER_TEMPLATE)
    if resource is None:
        raise TestRecordTemplateResourceError(
            "The managed Template folder is not registered. Ask the administrator to restore it for Test Record generation."
        )
    if not resource.active:
        raise TestRecordTemplateResourceError(
            f"The managed Template folder is inactive. Ask the administrator to reactivate it.\n{resource.path}"
        )
    return discover_test_record_template(Path(resource.path))


def discover_test_record_template(template_folder: Path) -> Path:
    """Discover the unique FDQF-E-036 Test Record template in a template folder."""
    folder = Path(template_folder)
    if not folder.is_dir():
        raise TestRecordTemplateResourceError(
            f"The managed Template folder is missing or inaccessible. Restore access to the folder.\n{folder}"
        )
    try:
        matches = matching_generation_templates(folder, "test_record")
    except OSError as exc:
        raise TestRecordTemplateResourceError(
            f"The managed Template folder cannot be read. Check access and try again.\n{folder}"
        ) from exc
    if not matches:
        raise TestRecordTemplateResourceError(
            "Test Record template not found. Place a .docx with both FDQF-E-036 and Test Record in its name "
            f"in the managed Template folder.\n{folder}"
        )
    if len(matches) > 1:
        names = ", ".join(path.name for path in matches)
        raise TestRecordTemplateResourceError(
            f"Multiple Test Record templates found ({names}). Keep only the intended FDQF-E-036 template "
            f"in the managed Template folder.\n{folder}"
        )
    return matches[0]
