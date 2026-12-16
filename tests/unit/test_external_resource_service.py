from __future__ import annotations

import zipfile
from pathlib import Path
from types import SimpleNamespace
from xml.sax.saxutils import escape

from docx import Document

from backend.application.external_resource_service import (
    ExternalResourceNotFoundError,
    ExternalResourceService,
    WorksheetNameUpdate,
)
from backend.domain import (
    ExternalResource,
    ExternalResourceType,
    ExternalResourceValidationStatus,
)


def test_ir_dwv_template_validation_uses_layout_and_lock_probe_without_office(tmp_path):
    import shutil
    template = tmp_path / "IR&DWV Template.xlsx"
    shutil.copyfile(Path(__file__).parents[1] / "fixtures" / "ir_dwv" / "IR_DWV_Template.xlsx", template)
    service = ExternalResourceService(_Store(), office=_FakeOffice())
    service.upsert_resource(ExternalResourceType.IR_DWV_RECORD_TEMPLATE, template, active=True)
    assert service.validate_resource(ExternalResourceType.IR_DWV_RECORD_TEMPLATE).validation_status is ExternalResourceValidationStatus.VALID
    lock = template.with_name("~$" + template.name)
    lock.write_bytes(b"lock")
    result = service.validate_resource(ExternalResourceType.IR_DWV_RECORD_TEMPLATE)
    assert result.validation_status is ExternalResourceValidationStatus.INVALID
    assert result.validation_failure_reason
    lock.unlink()
    template.write_bytes(b"not a zip")
    result = service.validate_resource(ExternalResourceType.IR_DWV_RECORD_TEMPLATE)
    assert result.validation_status is ExternalResourceValidationStatus.INVALID
    assert "readable" in result.validation_failure_reason


def test_external_resource_service_upserts_and_validates_folder_template(
    tmp_path: Path,
) -> None:
    template = tmp_path / "template"
    (template / "{DL_NUMBER}").mkdir(parents=True)
    store = _Store()
    service = ExternalResourceService(store, office=_FakeOffice())

    registered = service.upsert_resource(
        ExternalResourceType.PROJECT_FOLDER_TEMPLATE,
        template,
        active=True,
    )
    validated = service.validate_resource(ExternalResourceType.PROJECT_FOLDER_TEMPLATE)

    assert registered.resource_type is ExternalResourceType.PROJECT_FOLDER_TEMPLATE
    assert validated.validation_status is ExternalResourceValidationStatus.VALID
    assert validated.validation_failure_reason is None
    assert validated.last_validated_at


def test_external_resource_service_validates_empty_project_output_root(
    tmp_path: Path,
) -> None:
    output_root = tmp_path / "projects"
    output_root.mkdir()
    store = _Store()
    service = ExternalResourceService(store, office=_FakeOffice())

    service.upsert_resource(
        ExternalResourceType.PROJECT_OUTPUT_ROOT,
        output_root,
        active=True,
    )
    validated = service.validate_resource(ExternalResourceType.PROJECT_OUTPUT_ROOT)

    assert validated.validation_status is ExternalResourceValidationStatus.VALID
    assert validated.validation_failure_reason is None


def test_external_resource_service_validates_public_project_location(
    tmp_path: Path,
) -> None:
    public_root = tmp_path / "public"
    public_root.mkdir()
    store = _Store()
    service = ExternalResourceService(store, office=_FakeOffice())

    service.upsert_resource(
        ExternalResourceType.OFFICIAL_PUBLIC_DRIVE_ROOT,
        public_root,
        active=True,
    )

    public = service.validate_resource(ExternalResourceType.OFFICIAL_PUBLIC_DRIVE_ROOT)

    assert public.validation_status is ExternalResourceValidationStatus.VALID


def test_external_resource_service_records_invalid_excel_reason(tmp_path: Path) -> None:
    missing = tmp_path / "missing.xlsx"
    store = _Store()
    service = ExternalResourceService(store, office=_FakeOffice())
    service.upsert_resource(
        ExternalResourceType.LTR_WORKBOOK,
        missing,
        active=True,
    )

    validated = service.validate_resource(ExternalResourceType.LTR_WORKBOOK)

    assert validated.validation_status is ExternalResourceValidationStatus.INVALID
    assert "Expected an existing file" in (validated.validation_failure_reason or "")


def test_external_resource_service_uses_office_facade_for_docx(tmp_path: Path) -> None:
    template = tmp_path / "template.docx"
    template.write_bytes(b"docx")
    office = _FakeOffice()
    service = ExternalResourceService(_Store(), office=office)
    service.upsert_resource(
        ExternalResourceType.APPLICATION_FORM_TEMPLATE,
        template,
        active=True,
    )

    validated = service.validate_resource(ExternalResourceType.APPLICATION_FORM_TEMPLATE)

    assert validated.validation_status is ExternalResourceValidationStatus.VALID
    assert office.word_reads == [template]


def test_external_resource_service_reads_real_docx_template(tmp_path: Path) -> None:
    template = tmp_path / "application-template.docx"
    document = Document()
    document.add_paragraph("Laboratory Testing Request")
    document.save(template)
    service = ExternalResourceService(_Store())
    service.upsert_resource(
        ExternalResourceType.APPLICATION_FORM_TEMPLATE,
        template,
        active=True,
    )

    validated = service.validate_resource(ExternalResourceType.APPLICATION_FORM_TEMPLATE)

    assert validated.validation_status is ExternalResourceValidationStatus.VALID


def test_external_resource_service_reads_real_xlsx_resource(tmp_path: Path) -> None:
    workbook = tmp_path / "standard-record.xlsx"
    _write_minimal_xlsx(
        workbook,
        "Standard Records",
        ("", "文 件 编 号", "文 件 名 称", "备注"),
    )
    service = ExternalResourceService(_Store())
    service.upsert_resource(
        ExternalResourceType.STANDARD_RECORD_EXCEL,
        workbook,
        active=True,
        worksheet_name=WorksheetNameUpdate(supplied=True, value="Standard Records"),
    )

    validated = service.validate_resource(ExternalResourceType.STANDARD_RECORD_EXCEL)

    assert validated.validation_status is ExternalResourceValidationStatus.VALID


def test_external_resource_service_rejects_xlsx_with_missing_structure(
    tmp_path: Path,
) -> None:
    workbook = tmp_path / "standard-record.xlsx"
    _write_minimal_xlsx(workbook, "Standard Records", ("", "Wrong Header"))
    service = ExternalResourceService(_Store())
    service.upsert_resource(
        ExternalResourceType.STANDARD_RECORD_EXCEL,
        workbook,
        active=True,
        worksheet_name=WorksheetNameUpdate(supplied=True, value="Standard Records"),
    )

    validated = service.validate_resource(ExternalResourceType.STANDARD_RECORD_EXCEL)

    assert validated.validation_status is ExternalResourceValidationStatus.INVALID
    assert validated.validation_failure_reason


def test_external_resource_service_probes_legacy_xls_for_standard_and_equipment(
    tmp_path: Path,
) -> None:
    standard = tmp_path / "standard-record.xls"
    equipment = tmp_path / "equipment.xls"
    standard.write_bytes(b"legacy")
    equipment.write_bytes(b"legacy")
    office = _FakeOffice()
    service = ExternalResourceService(_Store(), office=office)
    service.upsert_resource(
        ExternalResourceType.STANDARD_RECORD_EXCEL,
        standard,
        active=True,
    )
    service.upsert_resource(
        ExternalResourceType.EQUIPMENT_CALIBRATION_EXCEL,
        equipment,
        active=True,
    )

    standard_validated = service.validate_resource(
        ExternalResourceType.STANDARD_RECORD_EXCEL
    )
    equipment_validated = service.validate_resource(
        ExternalResourceType.EQUIPMENT_CALIBRATION_EXCEL
    )

    assert standard_validated.validation_status is ExternalResourceValidationStatus.VALID
    assert equipment_validated.validation_status is ExternalResourceValidationStatus.VALID
    assert office.excel_probes == [standard, equipment]


def test_equipment_resource_validation_accepts_the_legacy_all_equip_layout(
    tmp_path: Path,
) -> None:
    equipment = tmp_path / "equipment.xls"
    equipment.write_bytes(b"legacy")
    office = _SequencedProbeOffice(
        SimpleNamespace(valid=False, failure_reason="No worksheet matched."),
        SimpleNamespace(valid=True, failure_reason=None),
    )
    service = ExternalResourceService(_Store(), office=office)
    service.upsert_resource(
        ExternalResourceType.EQUIPMENT_CALIBRATION_EXCEL,
        equipment,
        active=True,
    )

    validated = service.validate_resource(
        ExternalResourceType.EQUIPMENT_CALIBRATION_EXCEL
    )

    assert validated.validation_status is ExternalResourceValidationStatus.VALID
    assert len(office.probe_rules) == 2
    legacy_rules = office.probe_rules[1]
    assert legacy_rules["expected_sheet_names"] == ("All Equip.",)
    assert legacy_rules["layout"].header_row_number == 4
    assert legacy_rules["layout"].required_header_columns[0] == (
        "Item (Equipment Name)",
        1,
    )


def test_external_resource_service_rejects_unregistered_resource() -> None:
    service = ExternalResourceService(_Store(), office=_FakeOffice())

    try:
        service.validate_resource(ExternalResourceType.LTR_WORKBOOK)
    except ExternalResourceNotFoundError as exc:
        assert "ltr_workbook" in str(exc)
    else:
        raise AssertionError("Expected missing resource error.")


class _Store:
    """In-memory external resource store for service tests."""

    def __init__(self) -> None:
        self.resources: dict[ExternalResourceType, ExternalResource] = {}

    def list_all(self) -> list[ExternalResource]:
        """Return all resources."""
        return list(self.resources.values())

    def get_by_type(
        self,
        resource_type: ExternalResourceType,
    ) -> ExternalResource | None:
        """Return a resource by type."""
        return self.resources.get(resource_type)

    def upsert(self, resource: ExternalResource) -> ExternalResource:
        """Store a resource."""
        self.resources[resource.resource_type] = resource
        return resource

    def save_validation(self, expected: ExternalResource, validated: ExternalResource) -> ExternalResource | None:
        current = self.get_by_type(expected.resource_type)
        return self.upsert(validated) if current == expected else current


class _FakeOffice:
    """Fake Office facade for service tests."""

    def __init__(self) -> None:
        self.word_reads: list[Path] = []
        self.excel_reads: list[Path] = []
        self.excel_probes: list[Path] = []

    def read_word_document(self, source_path: Path) -> object:
        """Record Word reads."""
        self.word_reads.append(source_path)
        return object()

    def read_excel_workbook(self, source_path: Path) -> object:
        """Record Excel reads."""
        self.excel_reads.append(source_path)
        return object()

    def probe_excel_structure(self, source_path: Path, **_rules: object) -> object:
        """Record structure probes."""
        self.excel_probes.append(source_path)
        return SimpleNamespace(valid=True, failure_reason=None)


class _SequencedProbeOffice(_FakeOffice):
    def __init__(self, *results: object) -> None:
        super().__init__()
        self._results = list(results)
        self.probe_rules: list[dict[str, object]] = []

    def probe_excel_structure(self, source_path: Path, **rules: object) -> object:
        self.excel_probes.append(source_path)
        self.probe_rules.append(rules)
        return self._results.pop(0)


def _write_minimal_xlsx(
    path: Path,
    sheet_name: str,
    headers: tuple[str, ...],
) -> None:
    """Write a minimal XLSX workbook package with one sheet."""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                "</Types>"
            ),
        )
        archive.writestr(
            "_rels/.rels",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                "</Relationships>"
            ),
        )
        archive.writestr(
            "xl/workbook.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                f'<sheets><sheet name="{escape(sheet_name)}" sheetId="1" r:id="rId1"/></sheets>'
                "</workbook>"
            ),
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                "</Relationships>"
            ),
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                f"<sheetData>{_header_row_xml(headers)}{_data_row_xml()}</sheetData>"
                "</worksheet>"
            ),
        )


def _header_row_xml(headers: tuple[str, ...]) -> str:
    """Return one XLSX row with inline header strings."""
    cells = []
    for column_index, value in enumerate(headers):
        reference = f"{chr(65 + column_index)}2"
        cells.append(f'<c r="{reference}" t="inlineStr"><is><t>{value}</t></is></c>')
    return f'<row r="2">{"".join(cells)}</row>'


def _data_row_xml() -> str:
    """Return one nonblank record row required by the workbook contract."""
    return (
        '<row r="3">'
        '<c r="B3" t="inlineStr"><is><t>STD-001</t></is></c>'
        '<c r="C3" t="inlineStr"><is><t>Sample standard</t></is></c>'
        "</row>"
    )


def test_ltr_checks_every_year_at_absolute_coordinates_and_accepts_empty_register(tmp_path):
    import pytest
    from openpyxl import Workbook

    path = tmp_path / "LTR.xlsx"
    service = ExternalResourceService(_Store())
    kind = ExternalResourceType.LTR_WORKBOOK
    book = Workbook()
    book.active.title = "2026 Notes"
    for year in ("2025", "2026"):
        sheet = book.create_sheet(year)
        sheet["D1"], sheet["E1"], sheet["G1"] = " dl ", " PROJECT\nType ", "test  Item"
    book.save(path)
    assert service.upsert_resource(kind, path, True, checked=True).validation_status is ExternalResourceValidationStatus.VALID
    for column in ("D", "E", "G"):
        original = sheet[column + "1"].value
        sheet[column + "1"] = None
        sheet[column + "2"] = original
        sheet["H1"] = original
        book.save(path)
        with pytest.raises(ValueError, match="2026.*" + column + "1"):
            service.upsert_resource(kind, path, True, checked=True)
        checked = service.validate_resource(kind)
        assert checked.validation_status is ExternalResourceValidationStatus.INVALID
        assert column + "1" in checked.validation_failure_reason
        sheet[column + "1"] = original
    book.close()


def test_legacy_ltr_checks_fixed_headers_and_releases_reader(tmp_path, monkeypatch):
    import pytest
    import xlrd

    path = tmp_path / "LTR.xls"
    path.write_bytes(b"fake")
    service = ExternalResourceService(_Store())
    kind = ExternalResourceType.LTR_WORKBOOK
    with pytest.raises(ValueError):
        service.upsert_resource(kind, path, True, checked=True)
    opened = []
    cells = ["", "", "", "DL", "Project Type", "", "Test Item"]

    def reader(source, *, on_demand):
        assert on_demand
        opened.append(source)
        sheet = SimpleNamespace(nrows=1, row_values=lambda i, start, stop: cells[start:stop])
        return SimpleNamespace(sheet_names=lambda: ["2025"], sheet_by_name=lambda name: sheet,
                               release_resources=lambda: opened.pop())

    monkeypatch.setattr(xlrd, "open_workbook", reader)
    service.upsert_resource(kind, path, True, checked=True)
    assert not opened
    cells[6] = "Equipment"
    assert service.validate_resource(kind).validation_status is ExternalResourceValidationStatus.INVALID
    assert not opened


    def encrypted(*args, **kwargs):
        raise xlrd.biffh.XLRDError("Workbook is encrypted")

    monkeypatch.setattr(xlrd, "open_workbook", encrypted)
    with pytest.raises(ValueError, match="Choose a readable original"):
        service.upsert_resource(kind, path, True, checked=True)
    assert service.validate_resource(kind).validation_status is ExternalResourceValidationStatus.INVALID
