"""An immutable Application Form import, independent of any output file."""

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class ApplicationOriginal:
    project_id: str
    form_id: str
    revision: int
    source_name: str
    output_name: str
    source_asset_id: str | None
    sha256: str
    data: bytes = field(repr=False)
    fields_json: str = field(repr=False)
    imported_at: str
