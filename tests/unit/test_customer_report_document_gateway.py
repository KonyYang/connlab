from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from hashlib import sha256
from types import SimpleNamespace
import shutil
import msoffcrypto
from zipfile import ZipFile

import pytest
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt

from backend.infrastructure.office import customer_report_document_gateway as gateway_module
from backend.infrastructure.office.customer_report_document_gateway import (
    CustomerReportDocumentGateway,
)
from backend.infrastructure.office.office_protected_document_gateway import (
    WordPackageProtectionState,
)
from backend.shared.office_document_password import OFFICE_DOCUMENT_PASSWORD
from backend.application.customer_report_projection_service import CustomerReportReadError


@pytest.mark.parametrize(('internal_number', 'customer_number'), (
    ('DL-2025-06-077 Rev. B', 'DL-2025-06-077-CR Rev. B'),
    ('DL-2025-06-077 Rev.B', 'DL-2025-06-077-CR Rev.B'),
))
def test_customer_number_keeps_the_report_revision_after_cr(internal_number, customer_number):
    from backend.infrastructure.office.customer_report_document_gateway import _customer_report_number

    assert _customer_report_number(internal_number) == customer_number


def test_reads_lineage_from_encrypted_report_without_changing_original(tmp_path):
    plain = tmp_path / "plain.docx"
    Document().save(plain)
    with ZipFile(plain, "a") as package:
        package.writestr("docProps/custom.xml", (
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/custom-properties" '
            'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            '<property name="ConnLabSourceReportSHA256"><vt:lpwstr>'
            + "a" * 64 + '</vt:lpwstr></property></Properties>'
        ))
    protected = tmp_path / "protected.docx"
    with plain.open("rb") as source, protected.open("wb") as output:
        msoffcrypto.OfficeFile(source).encrypt(OFFICE_DOCUMENT_PASSWORD, output)
    before = protected.read_bytes(), protected.stat().st_mtime_ns
    assert CustomerReportDocumentGateway().read_source_report_sha256(protected) == "a" * 64
    assert (protected.read_bytes(), protected.stat().st_mtime_ns) == before


def test_invalid_lineage_xml_is_not_reported_as_missing_fingerprint(tmp_path):
    report = tmp_path / "report.docx"
    Document().save(report)
    with ZipFile(report, "a") as package:
        package.writestr("docProps/custom.xml", b"<broken")
    with pytest.raises(CustomerReportReadError, match="source information"):
        CustomerReportDocumentGateway().read_source_report_sha256(report)


def test_protected_report_with_unknown_password_is_preserved(tmp_path):
    plain = tmp_path / "plain.docx"
    Document().save(plain)
    report = tmp_path / "protected.docx"
    with plain.open("rb") as source, report.open("wb") as output:
        msoffcrypto.OfficeFile(source).encrypt("isolated-test-password", output)
    before = report.read_bytes(), report.stat().st_mtime_ns
    with pytest.raises(CustomerReportReadError, match="password protection"):
        CustomerReportDocumentGateway().read_source_report_sha256(report)
    assert (report.read_bytes(), report.stat().st_mtime_ns) == before


def test_customer_report_gateway_rejects_missing_internal_source(tmp_path: Path) -> None:
    template = tmp_path / "E-4515.docx"
    template.write_bytes(b"template")

    with pytest.raises(FileNotFoundError, match="Internal report source"):
        CustomerReportDocumentGateway().generate_customer_report(
            source_path=tmp_path / "missing.docx",
            template_path=template,
            output_path=tmp_path / "customer.docx",
        )


def test_customer_report_gateway_never_overwrites_source(tmp_path: Path) -> None:
    source = tmp_path / "internal.docx"
    template = tmp_path / "E-4515.docx"
    source.write_bytes(b"internal")
    template.write_bytes(b"template")

    with pytest.raises(ValueError, match="must not replace"):
        CustomerReportDocumentGateway().generate_customer_report(
            source_path=source,
            template_path=template,
            output_path=source,
        )
    assert source.read_bytes() == b"internal"


def test_generated_customer_report_records_current_internal_fingerprint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "internal.docx"
    _minimal_document(source, customer=False)
    template = tmp_path / "E-4515_F.docx"
    _minimal_document(template, customer=True)
    output = tmp_path / "customer.docx"
    monkeypatch.setattr(
        "backend.infrastructure.office.customer_report_document_gateway._generate_with_word",
        lambda source_path, target_path: None,
    )

    gateway = CustomerReportDocumentGateway()
    gateway.generate_customer_report(
        source_path=source,
        template_path=template,
        output_path=output,
    )

    assert gateway.read_source_report_sha256(output) == sha256(source.read_bytes()).hexdigest()
    assert gateway.read_source_report_sha256(template) is None


@pytest.mark.parametrize("event", ["success", "changed_source", "output_appeared", "word_failed"])
def test_long_customer_paths_use_private_copies_and_publish_only_completed_outputs(
    portable_tmp_path, monkeypatch, event,
):
    root = portable_tmp_path
    source_parent = root / "internal"
    source_parent.mkdir()
    source = (source_parent / "short.docx" if event == "word_failed" else
              source_parent / ("s" * (265 - len(str(source_parent)) - 6) + ".docx"))
    output_parent = root / "review"
    while len(str(output_parent)) < 225:
        output_parent /= "nested-report-cache"
    output_parent.mkdir(parents=True)
    output = output_parent / "Customer Project Qualification Report Rev A.docx"
    template = root / "E-4515.docx"
    _minimal_document(source, customer=False)
    _minimal_document(template, customer=True)
    source_bytes, template_bytes = source.read_bytes(), template.read_bytes()
    used = []

    def generate(word_source, word_target):
        used.extend([word_source, word_target])
        assert len(str(word_source.resolve())) < 240
        assert len(str(word_target.resolve())) < 240
        assert word_source.read_bytes() == source_bytes
        assert word_target.read_bytes() == template_bytes
        if event == "changed_source":
            source.write_bytes(b"new operator edits")
        elif event == "output_appeared":
            output.write_bytes(b"operator draft")
        elif event == "word_failed":
            raise ValueError("Word stopped")

    monkeypatch.setattr(gateway_module, "_generate_with_word", generate)
    gateway = CustomerReportDocumentGateway()
    args = dict(source_path=source, template_path=template, output_path=output)
    if event == "success":
        assert gateway.generate_customer_report(**args) == output
        assert gateway.read_source_report_sha256(output) == sha256(source_bytes).hexdigest()
    elif event == "output_appeared":
        with pytest.raises(FileExistsError):
            gateway.generate_customer_report(**args)
        assert output.read_bytes() == b"operator draft"
    else:
        with pytest.raises(ValueError, match="changed during" if event == "changed_source" else "Word stopped"):
            gateway.generate_customer_report(**args)
        assert not output.exists()
    assert template.read_bytes() == template_bytes
    assert source.read_bytes() == (b"new operator edits" if event == "changed_source" else source_bytes)
    assert all(not path.exists() for path in used)
    assert not list(output_parent.glob(".customer-report.*"))


def test_customer_report_gateway_retries_transient_word_file_lock(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "internal.docx"
    _minimal_document(source, customer=False)
    template = tmp_path / "E-4515_F.docx"
    _minimal_document(template, customer=True)
    output = tmp_path / "customer.docx"
    attempts = 0
    original_write = gateway_module._write_source_report_sha256

    def write_after_word_releases_file(path: Path, fingerprint: str) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            lock_error = PermissionError(13, "file is being used", str(path))
            lock_error.winerror = 32
            raise lock_error
        original_write(path, fingerprint)

    monkeypatch.setattr(gateway_module, "_generate_with_word", lambda *_args: None)
    monkeypatch.setattr(
        gateway_module,
        "_write_source_report_sha256",
        write_after_word_releases_file,
    )

    CustomerReportDocumentGateway(
        transient_retry_delay=lambda _seconds: None,
    ).generate_customer_report(
        source_path=source,
        template_path=template,
        output_path=output,
    )

    assert attempts == 2
    assert output.is_file()


def test_customer_report_gateway_does_not_retry_regular_permission_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "internal.docx"
    _minimal_document(source, customer=False)
    template = tmp_path / "E-4515_F.docx"
    _minimal_document(template, customer=True)
    attempts = 0

    def reject_write(_path: Path, _fingerprint: str) -> None:
        nonlocal attempts
        attempts += 1
        raise PermissionError(13, "access denied")

    monkeypatch.setattr(gateway_module, "_generate_with_word", lambda *_args: None)
    monkeypatch.setattr(gateway_module, "_write_source_report_sha256", reject_write)

    with pytest.raises(PermissionError, match="access denied"):
        CustomerReportDocumentGateway(
            transient_retry_delay=lambda _seconds: None,
        ).generate_customer_report(
            source_path=source,
            template_path=template,
            output_path=tmp_path / "customer.docx",
        )

    assert attempts == 1


def test_customer_report_restores_template_password_protection_after_audit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "internal.docx"
    _minimal_document(source, customer=False)
    template = tmp_path / "protected-E-4515_F.docx"
    _minimal_document(template, customer=True)
    output = tmp_path / "customer.docx"
    calls: list[tuple[str, Path]] = []

    class _ProtectedPackageGateway:
        def stage_editable_copy(self, source_path: Path, output_path: Path):
            calls.append(("stage", source_path))
            shutil.copy2(source_path, output_path)
            return WordPackageProtectionState(was_password_protected=True)

        def restore_password_protection(self, editable_path: Path, state) -> None:
            assert state.was_password_protected is True
            assert editable_path.is_file()
            calls.append(("restore", editable_path))

    monkeypatch.setattr(
        "backend.infrastructure.office.customer_report_document_gateway._generate_with_word",
        lambda source_path, target_path: None,
    )

    CustomerReportDocumentGateway(
        protected_package_gateway=_ProtectedPackageGateway(),
    ).generate_customer_report(
        source_path=source,
        template_path=template,
        output_path=output,
    )

    assert calls[0] == ("stage", template)
    assert calls[1][0] == "restore"
    assert output.is_file()


def test_customer_report_gateway_uses_short_word_working_copy_names(
    portable_tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = portable_tmp_path / "internal.docx"
    _minimal_document(source, customer=False)
    template = portable_tmp_path / "E-4515_F.docx"
    _minimal_document(template, customer=True)
    output = portable_tmp_path / ("DL-001-CR " + "Long qualification report name " * 5 + ".docx")
    opened_targets: list[Path] = []

    def capture_word_target(_source_path: Path, target_path: Path) -> None:
        opened_targets.append(Path(target_path))

    monkeypatch.setattr(
        "backend.infrastructure.office.customer_report_document_gateway._generate_with_word",
        capture_word_target,
    )

    CustomerReportDocumentGateway().generate_customer_report(
        source_path=source,
        template_path=template,
        output_path=output,
    )

    assert len(opened_targets) == 1
    assert opened_targets[0].parent == output.parent
    assert len(opened_targets[0].name) <= 64


def test_customer_report_gateway_reports_word_and_verification_stages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "internal.docx"
    _minimal_document(source, customer=False)
    template = tmp_path / "E-4515_F.docx"
    _minimal_document(template, customer=True)
    stages: list[str] = []

    def generate_in_word(_source_path, _target_path, *, progress) -> None:
        progress("opening_word")
        progress("copying_content")

    monkeypatch.setattr(gateway_module, "_generate_with_word", generate_in_word)

    CustomerReportDocumentGateway().generate_customer_report(
        source_path=source,
        template_path=template,
        output_path=tmp_path / "customer.docx",
        progress=stages.append,
    )

    assert stages == [
        "preparing_template",
        "opening_word",
        "copying_content",
        "verifying_output",
        "protecting_output",
    ]


def test_customer_report_gateway_rejects_internal_disclosure_in_body(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "internal.docx"
    _minimal_document(source, customer=False)
    template = tmp_path / "E-4515_F.docx"
    _minimal_document(template, customer=True)

    def retain_internal_disclosure(_source_path: Path, target_path: Path) -> None:
        document = Document(target_path)
        document.add_paragraph(
            "This Laboratory Test Report shall not be reproduced except in full "
            "unless written permission is received from the Laboratory Manager."
        )
        document.save(target_path)

    monkeypatch.setattr(
        "backend.infrastructure.office.customer_report_document_gateway._generate_with_word",
        retain_internal_disclosure,
    )

    with pytest.raises(ValueError, match="internal-only disclosures"):
        CustomerReportDocumentGateway().generate_customer_report(
            source_path=source,
            template_path=template,
            output_path=tmp_path / "customer.docx",
        )


def test_customer_report_gateway_rejects_template_report_number_placeholder(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "internal.docx"
    _minimal_document(source, customer=False)
    template = tmp_path / "E-4515_F.docx"
    _minimal_document(template, customer=True)
    template_document = Document(template)
    template_document.sections[0].first_page_header.tables[0].cell(2, 0).text = (
        "WW-XXXX-YY-ZZZ-CR"
    )
    template_document.save(template)
    monkeypatch.setattr(
        "backend.infrastructure.office.customer_report_document_gateway._generate_with_word",
        lambda source_path, target_path: None,
    )

    with pytest.raises(ValueError, match="placeholder"):
        CustomerReportDocumentGateway().generate_customer_report(
            source_path=source,
            template_path=template,
            output_path=tmp_path / "customer.docx",
        )


@pytest.mark.office_integration
def test_customer_report_fills_an_independent_second_section_first_page_header(tmp_path):
    source = tmp_path / "internal.docx"
    _minimal_document(source, customer=False)
    internal = Document(source)
    header = internal.sections[0].first_page_header
    header.tables[0].add_column(Pt(60))
    header.tables[0].cell(4, 1).text = "Sample qualification"
    internal.save(source)

    template = tmp_path / "E-4515.docx"
    customer = Document()
    customer.sections[0].different_first_page_header_footer = True
    customer.add_section()
    for index, section in enumerate(customer.sections):
        first = section.first_page_header
        first.is_linked_to_previous = False
        table = first.add_table(rows=5, cols=3, width=Pt(360))
        table.cell(0, 1).text = "CUSTOMER TEST REPORT"
        table.cell(2, 0).text = "WW-XXXX-YY-ZZZ"
        table.cell(0, 2).text = f"Section {index + 1}"
        if index == 1:
            extra = first.add_table(rows=1, cols=1, width=Pt(360)).cell(0, 0).paragraphs[0]
            extra.add_run("Report No. ")
            extra.add_run("WW-XXXX-").bold = True
            extra.add_run("YY-ZZZ-CR")
        section.header.is_linked_to_previous = False
        section.header.add_table(rows=1, cols=1, width=Pt(360)).cell(0, 0).text = "Report No. XX-YY-ZZZ"
    customer.save(template)
    source_before, template_before = source.read_bytes(), template.read_bytes()

    output = CustomerReportDocumentGateway().generate_customer_report(
        source_path=source, template_path=template, output_path=tmp_path / "customer.docx",
    )
    sections = Document(output).sections
    assert not sections[1].first_page_header.is_linked_to_previous
    for index, section in enumerate(sections):
        table = section.first_page_header.tables[0]
        assert table.cell(2, 0).text == "DL-001-CR"
        assert table.cell(4, 0).text == "Sample qualification"
        assert table.cell(0, 2).text == f"Section {index + 1}"
        assert section.header.tables[0].cell(0, 0).text == "Report No. DL-001-CR"
    extra = next(p for table in sections[1].first_page_header.tables
                 for row in table.rows for cell in row.cells for p in cell.paragraphs
                 if p.text == "Report No. DL-001-CR")
    assert extra.runs[1].text.startswith("DL-001") and extra.runs[1].bold
    assert source.read_bytes() == source_before
    assert template.read_bytes() == template_before


@pytest.mark.parametrize("headers,values,expected", [
    (
        ["Description", "Part #", "Lot", "Base Material", "Contact Plating",
         "Lubricant", "Housing Material"],
        ["Connector", "P-1", "L-1", "C7025R-H", "Gold PE123", "PE456", "LCP E130i"],
        ["Connector", "P-1", "L-1", "Copper Alloy", "Gold Lubricant", "PE456",
         "High Temperature Resin"],
    ),
    (
        ["Description", "Part #", "Base\nMaterial", "Contact\nPlating", "Lubricant",
         "Housing\nMaterial"],
        ["Connector", "P-1", "CuNiSi C7025", "Gold PE123", "PE456", "PA9T G1300"],
        ["Connector", "P-1", "Copper Alloy", "Gold Lubricant", "PE456",
         "High Temperature Resin"],
    ),
    (
        ["Description", "Part #", "Housing Material", "Lot", "Contact Plating", "Base Mat."],
        ["Connector", "P-1", "PPS 40% GF", "L-1", "Gold", "Phosphor Bronze C5191"],
        ["Connector", "P-1", "High Temperature Resin", "L-1", "Gold", "Copper Alloy"],
    ),
    (
        ["Description", "Part #", "Lot#", "Base Mat’l", "Contact\n Plating",
         "Contact Lubricant", "Housing Material"],
        ["Connector", "P-1", "L-1", "HP: C18070;", "Gold", "PE456", "HTN"],
        ["Connector", "P-1", "L-1", "Copper Alloy", "Gold", "PE456", "High Temperature Resin"],
    ),
    (
        ["Description", "Part #", "Base Material", "Housing Material"],
        ["Connector", "P-1", " Copper\nAlloy ", " High Temperature Resin "],
        ["Connector", "P-1", "Copper Alloy", "High Temperature Resin"],
    ),
])
def test_customer_report_generalizes_sample_materials_without_changing_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, headers, values, expected,
) -> None:
    source = tmp_path / "internal.docx"
    template = tmp_path / "template.docx"
    output = tmp_path / "customer.docx"
    _minimal_document(source, customer=False)
    _minimal_document(template, customer=True)
    document = Document(source)
    sample = document.add_table(rows=2, cols=len(headers))
    for column, (header, value) in enumerate(zip(headers, values)):
        sample.cell(0, column).text = header
        sample.cell(1, column).text = value
    document.paragraphs[2]._p.addnext(sample._tbl)
    document.save(source)
    before = source.read_bytes(), template.read_bytes()

    monkeypatch.setattr(gateway_module, "_generate_with_word", _generate_samples_with_fake_word)
    CustomerReportDocumentGateway().generate_customer_report(
        source_path=source, template_path=template, output_path=output,
    )

    assert [cell.text for cell in Document(output).tables[0].rows[1].cells] == expected
    assert (source.read_bytes(), template.read_bytes()) == before


@pytest.mark.parametrize("base,housing", [
    ("C7025R-H", "High Temperature Resin"),
    ("Copper alloy", "High Temperature Resin"),
    ("CuSn6", "High Temperature Resin"),
    ("Copper Alloy", "LCP E130i"),
    (" Copper Alloy ", "High Temperature Resin"),
])
def test_customer_report_rejects_unredacted_sample_materials_before_publication(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, base, housing,
) -> None:
    source = tmp_path / "internal.docx"
    template = tmp_path / "template.docx"
    output = tmp_path / "customer.docx"
    _minimal_document(source, customer=False)
    _minimal_document(template, customer=True)
    document = Document(template)
    sample = document.add_table(rows=2, cols=4)
    for column, (header, value) in enumerate(zip(
        ["Description", "Part #", "Base Material", "Housing Material"],
        ["Connector", "P-1", base, housing],
    )):
        sample.cell(0, column).text = header
        sample.cell(1, column).text = value
    document.paragraphs[2]._p.addnext(sample._tbl)
    document.save(template)
    before = source.read_bytes(), template.read_bytes()
    # Simulate Word saving a legacy/unprocessed sample table; the real package audit must reject it.
    monkeypatch.setattr(gateway_module, "_generate_with_word", lambda *_args: None)

    with pytest.raises(ValueError, match="sample material"):
        CustomerReportDocumentGateway().generate_customer_report(
            source_path=source, template_path=template, output_path=output,
        )

    assert not output.exists()
    assert (source.read_bytes(), template.read_bytes()) == before
    assert not list(tmp_path.glob(".customer-report.*"))


@pytest.mark.parametrize("base,housing", [
    ("Stainless Steel SUS304", "N/A"),
    ("Stainless Steel SUS304", "Stainless Steel SUS304"),
    ("Aluminum 6061", "Aluminum 6061"),
    ("Copper Alloy", "Ceramic"),
    ("Copper Alloy", "Unclassified compound"),
    ("Aluminum 6061", "NA"),
    ("", ""),
    ("N/A", "Not Applicable"),
    ("-", "—"),
    ("Copper Alloy", "High Temperature Resin"),
])
def test_customer_report_preserves_non_copper_material_and_absent_housing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, base, housing,
) -> None:
    source = tmp_path / "internal.docx"
    template = tmp_path / "template.docx"
    output = tmp_path / "customer.docx"
    _minimal_document(source, customer=False)
    _minimal_document(template, customer=True)
    document = Document(source)
    sample = document.add_table(rows=2, cols=4)
    for column, (header, value) in enumerate(zip(
        ["Description", "Part #", "Base Material", "Housing Material"],
        ["Connector", "P-1", base, housing],
    )):
        sample.cell(0, column).text = header
        sample.cell(1, column).text = value
    document.paragraphs[2]._p.addnext(sample._tbl)
    document.save(source)
    monkeypatch.setattr(gateway_module, "_generate_with_word", _generate_samples_with_fake_word)

    CustomerReportDocumentGateway().generate_customer_report(
        source_path=source, template_path=template, output_path=output,
    )

    assert [cell.text for cell in Document(output).tables[0].rows[1].cells] == [
        "Connector", "P-1", base, housing,
    ]


def test_customer_report_uses_reviewed_sample_decisions_and_preserves_original_lineage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "internal.docx"
    template = tmp_path / "template.docx"
    output = tmp_path / "customer.docx"
    _minimal_document(source, customer=False)
    _minimal_document(template, customer=True)
    document = Document(source)
    sample = document.add_table(rows=6, cols=7)
    for column, header in enumerate([
        "Description", "Part #", "Lot#", "Base Mat’l", "Contact\n Plating",
        "Contact Lubricant", "Housing Material",
    ]):
        sample.cell(0, column).text = header
    rows = [
        ["Plug", "P-1", "L-1", "HP: C18070;", "Gold PE123", "PE456", "PA9T"],
        ["Receptacle", "P-2", "L-2", "HP: C19210", "Gold", "PE456", "HTN"],
        ["Test PCB", "Board-1", "L-3", "2oz. Cu", "Gold", "N/A", "FR4"],
        ["Test Fixture", "Fixture-1", "L-4", "Steel", "N/A", "N/A", "N/A"],
        ["Adapter", "Adapter-1", "L-5", "C7025", "N/A", "N/A", "PPS"],
    ]
    for row_index, values in enumerate(rows, start=1):
        for column, value in enumerate(values):
            sample.cell(row_index, column).text = value
    document.paragraphs[2]._p.addnext(sample._tbl)
    unrelated = deepcopy(sample._tbl)
    document.paragraphs[5]._p.addnext(unrelated)
    document.save(source)
    before = source.read_bytes(), template.read_bytes()
    monkeypatch.setattr(gateway_module, "_generate_with_word", _generate_samples_with_fake_word)

    with pytest.raises(ValueError, match="confirm which sample parts"):
        CustomerReportDocumentGateway().generate_customer_report(
            source_path=source, template_path=template, output_path=output,
        )
    from backend.infrastructure.office.customer_content_review import inspect_document, prepare_document
    reviewed = inspect_document(source)
    choices = {
        f["id"]: "keep" if f["label"] == "Test Fixture" else "omit"
        for f in reviewed["fields"] if f["kind"] == "sample"
    }
    prepared = prepare_document(source, tmp_path / "prepared.docx", choices)
    CustomerReportDocumentGateway().generate_customer_report(
        source_path=prepared, template_path=template, output_path=output,
        lineage_sha256=reviewed["source_sha256"],
    )

    result = Document(output)
    assert [[cell.text for cell in row.cells] for row in result.tables[0].rows[1:]] == [
        ["Plug", "P-1", "L-1", "Copper Alloy", "Gold Lubricant", "PE456", "High Temperature Resin"],
        ["Receptacle", "P-2", "L-2", "Copper Alloy", "Gold", "PE456", "High Temperature Resin"],
        ["Test Fixture", "Fixture-1", "L-4", "Steel", "N/A", "N/A", "N/A"],
    ]
    assert CustomerReportDocumentGateway().read_source_report_sha256(output) == sha256(before[0]).hexdigest()
    assert [[cell.text for cell in row.cells] for row in result.tables[1].rows[1:]] == rows
    assert (source.read_bytes(), template.read_bytes()) == before


@pytest.mark.parametrize("housing,description_width,housing_width,should_widen", [
    ("PA9T", 122, 53, True),
    ("HTN", 88, 53, False),
    ("HTN", 122, 95, False),
    ("N/A", 122, 53, False),
])
def test_customer_report_allocates_space_for_generic_housing_without_widening_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
    housing, description_width, housing_width, should_widen,
) -> None:
    source = tmp_path / "internal.docx"
    template = tmp_path / "template.docx"
    output = tmp_path / "customer.docx"
    _minimal_document(source, customer=False)
    _minimal_document(template, customer=True)
    document = Document(source)
    sample = document.add_table(rows=2, cols=7)
    widths = [description_width, 65, 43, 65, 65, 65, housing_width]
    for column, (header, value, width) in enumerate(zip(
        ["Description", "Part #", "Lot#", "Base Mat’l", "Contact Plating",
         "Contact Lubricant", "Housing Material"],
        ["Connector", "P-1", "L-1", "HP: C18070;", "Gold", "PE456", housing],
        widths,
    )):
        sample.cell(0, column).text = header
        sample.cell(1, column).text = value
        sample.columns[column].width = Pt(width)
        for row in sample.rows:
            row.cells[column].width = Pt(width)
    document.paragraphs[2]._p.addnext(sample._tbl)
    unrelated = deepcopy(sample._tbl)
    document.paragraphs[5]._p.addnext(unrelated)
    document.save(source)
    before = source.read_bytes(), template.read_bytes()
    monkeypatch.setattr(gateway_module, "_generate_with_word", _generate_samples_with_fake_word)

    CustomerReportDocumentGateway().generate_customer_report(
        source_path=source, template_path=template, output_path=output,
    )

    result = Document(output)
    after = [column.width.pt for column in result.tables[0].columns]
    assert sum(after) == pytest.approx(sum(widths))
    assert after[1:6] == pytest.approx(widths[1:6])
    if should_widen:
        assert after[6] > widths[6]
        assert after[0] < widths[0]
    else:
        assert after == pytest.approx(widths)
    assert [column.width.pt for column in result.tables[1].columns] == pytest.approx(widths)
    assert (source.read_bytes(), template.read_bytes()) == before


def _generate_samples_with_fake_word(source_path, target_path, *, reviewed_samples=False):
    """Copy raw source body as Word would, then use production sanitization against mutable cells."""
    source = Document(source_path)
    target = Document(target_path)
    for element in list(target.element.body):
        if element.tag != qn("w:sectPr"):
            target.element.body.remove(element)
    for element in source.element.body:
        if element.tag != qn("w:sectPr"):
            target.element.body.sectPr.addprevious(deepcopy(element))
    gateway_module._sanitize_customer_body(_WordDocument(target), reviewed_samples=reviewed_samples)
    target.save(target_path)


class _WordCollection:
    def __init__(self, values):
        self.values = values

    @property
    def Count(self):
        return len(self.values)

    def __call__(self, index):
        return self.values[index - 1]


class _WordCell:
    def __init__(self, cell):
        self.cell = cell
        self.Range = self

    @property
    def Text(self):
        return self.cell.text + "\r\x07"

    @Text.setter
    def Text(self, value):
        self.cell.text = value


class _WordRow:
    def __init__(self, row):
        self.row = row
        self.Cells = _WordCollection([_WordCell(cell) for cell in row.cells])

    def Delete(self):
        self.row._tr.getparent().remove(self.row._tr)


class _WordColumn:
    def __init__(self, table, index):
        self.table = table
        self.index = index

    @property
    def Width(self):
        return self.table.columns[self.index].width.pt

    def SetWidth(self, width, ruler_style):
        assert ruler_style == 0  # Word's wdAdjustNone keeps the other column widths unchanged.
        self.table.columns[self.index].width = Pt(width)
        for row in self.table.rows:
            row.cells[self.index].width = Pt(width)


class _WordTable:
    def __init__(self, table, document):
        self.table = table
        self.document = document
        self.Range = self

    @property
    def Rows(self):
        return _WordCollection([_WordRow(row) for row in self.table.rows])

    @property
    def Columns(self):
        return _WordCollection([
            _WordColumn(self.table, index) for index in range(len(self.table.columns))
        ])

    @property
    def Duplicate(self):
        return self

    @property
    def Text(self):
        return "\r".join(cell.text for row in self.table.rows for cell in row.cells)

    @property
    def Start(self):
        return self.document.positions()[self.table._tbl][0]

    @property
    def Cells(self):
        return _WordCollection([
            _WordCell(cell) for row in self.table.rows for cell in row.cells
        ])


class _WordRange:
    def __init__(self, document, start=0, end=None):
        self.document = document
        self.Start = start
        self.End = len(document.text()) if end is None else end
        self.Find = SimpleNamespace(ClearFormatting=lambda: None, Execute=self.find)

    def find(self):
        text = self.document.text()
        term = self.Find.Text
        if not getattr(self.Find, "MatchCase", True):
            text, term = text.lower(), term.lower()
        found = text.find(term, self.Start, self.End)
        if found == -1:
            return False
        self.Start, self.End = found, found + len(self.Find.Text)
        return True

    @property
    def Text(self):
        return self.document.text()[self.Start:self.End]

    @property
    def Duplicate(self):
        return _WordRange(self.document, self.Start, self.End)

    def Paragraphs(self, _index):
        text = self.document.text()
        start = text.rfind("\r", 0, self.Start) + 1
        end = text.find("\r", self.End)
        return SimpleNamespace(Range=_WordRange(self.document, start, end + 1))

    @property
    def Tables(self):
        positions = self.document.positions()
        return _WordCollection([
            _WordTable(table, self.document) for table in self.document.document.tables
            if self.Start <= positions[table._tbl][0] < self.End
        ])


class _WordDocument:
    def __init__(self, document):
        self.document = document
        self.Shapes = _WordCollection([])

    def positions(self):
        result = {}
        position = 0
        for element in self.document.element.body:
            text = (
                "".join(node.text or "" for node in element.iter(qn("w:t")))
                if element.tag == qn("w:p") else "table"
            )
            result[element] = position, text + "\r"
            position += len(text) + 1
        return result

    def text(self):
        return "".join(text for _position, text in self.positions().values())

    @property
    def Content(self):
        return _WordRange(self)

    @property
    def Tables(self):
        return _WordCollection([_WordTable(table, self) for table in self.document.tables])

    def Range(self, start, end):
        return _WordRange(self, start, end)


def test_body_cleanup_only_reads_cells_in_tables_with_legacy_labels(monkeypatch):
    document = Document()
    document.add_paragraph("6. TEST RESULTS")
    temperature = document.add_table(rows=3, cols=1)
    temperature_rows = ["Temperature rise", "#1 Max T-Rise", "#2 Max T-Rise"]
    for row, value in zip(temperature.rows, temperature_rows, strict=True):
        row.cells[0].text = value
    legacy = document.add_table(rows=5, cols=1)
    legacy_rows = ["Legacy labels", "12#", "mfg* part", "#3 Max T-Rise", "P12# raw"]
    for row, value in zip(legacy.rows, legacy_rows, strict=True):
        row.cells[0].text = value
    document.add_paragraph("8. REVISION RECORD")

    checked_tables = set()
    original_cells = _WordTable.Cells.fget

    def observe_cells(table):
        checked_tables.add(table.table.cell(0, 0).text)
        return original_cells(table)

    monkeypatch.setattr(_WordTable, "Cells", property(observe_cells))
    gateway_module._sanitize_customer_body(_WordDocument(document))

    assert [row.cells[0].text for row in temperature.rows] == temperature_rows
    assert [row.cells[0].text for row in legacy.rows] == [
        "Legacy labels", "12", "MFG part", "#3 Max T-Rise", "P12# raw",
    ]
    assert checked_tables == {"Legacy labels"}


def test_heading_index_performs_one_lookup_per_heading_and_reuses_matches() -> None:
    class _ParagraphRange:
        def __init__(self, text: str, start: int, end: int) -> None:
            self.Text = text
            self.Start = start
            self.End = end

        @property
        def Duplicate(self):
            return _ParagraphRange(self.Text, self.Start, self.End)

    class _Paragraph:
        def __init__(self, text: str, start: int, end: int) -> None:
            self.Range = _ParagraphRange(text, start, end)

    class _Paragraphs:
        def __init__(self, paragraph: _Paragraph) -> None:
            self._paragraph = paragraph

        def __call__(self, _index: int):
            return self._paragraph

    class _Finder:
        def __init__(self, search) -> None:
            self._search = search
            self.Text = ""

        def ClearFormatting(self) -> None:
            return None

        def Execute(self) -> bool:
            document = self._search._document
            document.lookup_count += 1
            position = document.text.find(
                self.Text,
                self._search.Start,
                self._search.End,
            )
            if position < 0:
                return False
            self._search.Start = position
            self._search.End = position + len(self.Text)
            self._search._paragraph = next(
                paragraph
                for paragraph in document.paragraphs
                if paragraph.Range.Start <= position < paragraph.Range.End
            )
            return True

    class _SearchRange:
        def __init__(self, document, start: int, end: int) -> None:
            self._document = document
            self._paragraph = None
            self.Start = start
            self.End = end

        @property
        def Duplicate(self):
            return _SearchRange(self._document, self.Start, self.End)

        @property
        def Find(self):
            return _Finder(self)

        @property
        def Paragraphs(self):
            return _Paragraphs(self._paragraph)

    class _Document:
        def __init__(self, text: str) -> None:
            self.text = text
            self.lookup_count = 0
            self.paragraphs = []
            start = 0
            for paragraph_text in text.split("\r")[:-1]:
                end = start + len(paragraph_text) + 1
                self.paragraphs.append(
                    _Paragraph(f"{paragraph_text}\r", start, end)
                )
                start = end
            self.Content = _SearchRange(self, 0, len(text))

        def Range(self, start: int, end: int):
            return _SearchRange(self, start, end)

    document = _Document(
        "cover\rPURPOSE\rbody\r2. CONCLUSIONS\rmore body\r"
        "REVISION RECORD\rtail\r"
    )

    headings = gateway_module._NumberedHeadingIndex.from_document(
        document,
        ((1, "PURPOSE"), (2, "CONCLUSIONS"), (8, "REVISION RECORD")),
    )
    purpose, purpose_text = headings.get(1, "PURPOSE")
    conclusions, conclusions_text = headings.get(2, "CONCLUSIONS")
    revision, revision_text = headings.get(8, "REVISION RECORD")
    headings.get(1, "PURPOSE")
    headings.get(8, "REVISION RECORD")

    assert document.lookup_count == 3
    assert (purpose.Start, purpose_text) == (6, "PURPOSE")
    assert (conclusions.Start, conclusions_text) == (19, "2. CONCLUSIONS")
    assert (revision.Start, revision_text) == (44, "REVISION RECORD")


def test_disclosure_scan_returns_only_matching_paragraph_offsets() -> None:
    text = (
        "Customer-visible introduction.\r"
        "This Laboratory Test Report shall not be reproduced except in full.\r"
        "Visible result paragraph.\r"
        "*.: internal note\r"
    )

    spans = gateway_module._internal_disclosure_spans(text)

    assert [text[start:end] for start, end in spans] == [
        "This Laboratory Test Report shall not be reproduced except in full.\r",
        "*.: internal note\r",
    ]


def test_customer_scan_stops_mixed_word_paragraphs_without_deleting_the_public_first_line():
    public = "* LLCR\v# 样品说明\v** ① Mating & Unmating\r"
    mixed = "* LLCR\v#. Internal use only.\r"
    text = public + mixed
    assert gateway_module._internal_disclosure_spans(text) == [(len(public), len(text))]
    with pytest.raises(ValueError, match="Review"):
        gateway_module._find_disclosure_paragraphs(_WordDocument(Document()), text)


@pytest.mark.parametrize("tail", [
    "#. Internal use only.", "*: Method scope.", "# Internal\nuse only.",
    "Results perfo\nrmed and results reported under another project.",
    "Inter\nnal use only.",
    "Inter\nnal use \nonly.",
    "This Labora\ntory Test\nReport shall not be reproduced except in full.",
    "This Laboratory Test\nReport shall not be reproduced except in full.",
])
def test_direct_customer_gateway_rejects_disclosures_after_word_breaks(tmp_path, monkeypatch, tail):
    source, template, output = (tmp_path / name for name in ("source.docx", "template.docx", "draft.docx"))
    _minimal_document(source, customer=False)
    _minimal_document(template, customer=True)
    internal = Document(source)
    internal.add_table(rows=1, cols=1).cell(0, 0).text = "1*"
    internal.add_paragraph("* LLCR\n" + tail)
    internal.save(source)
    before = source.read_bytes()

    def retain_note(source_path, target_path):
        draft = Document(target_path)
        draft.add_paragraph(Document(source_path).paragraphs[-1].text)
        draft.save(target_path)

    monkeypatch.setattr(gateway_module, "_generate_with_word", retain_note)
    with pytest.raises(ValueError, match="internal-only disclosures"):
        CustomerReportDocumentGateway().generate_customer_report(
            source_path=source, template_path=template, output_path=output)
    assert not output.exists() and source.read_bytes() == before


def test_customer_audit_keeps_ordinary_symbols_in_multiline_notes(tmp_path):
    target = tmp_path / "customer.docx"
    _minimal_document(target, customer=True)
    draft = Document(target)
    text = "* LLCR\n*LLCR\n# 样品说明\n** ① Mating & Unmating\n^"
    draft.add_paragraph(text)
    draft.save(target)
    gateway_module._audit_customer_report(target)
    assert Document(target).paragraphs[-1].text == text


def test_word_application_never_updates_external_links() -> None:
    class _Options:
        UpdateLinksAtOpen = True

    class _Word:
        Visible = True
        DisplayAlerts = 1
        ScreenUpdating = True
        AutomationSecurity = 0
        Options = _Options()

    word = _Word()

    gateway_module._configure_word_application(word)

    assert word.Visible is False
    assert word.DisplayAlerts == 0
    assert word.ScreenUpdating is False
    assert word.AutomationSecurity == 3
    assert word.Options.UpdateLinksAtOpen is False


def test_customer_body_destination_clears_only_second_section_placeholder() -> None:
    class _Range:
        def __init__(self, start: int, end: int) -> None:
            self.Start = start
            self.End = end
            self.deleted = False

        @property
        def Duplicate(self):
            return self

        def Delete(self) -> None:
            self.deleted = True

    class _Section:
        def __init__(self, start: int, end: int) -> None:
            self.Range = _Range(start, end)

    class _Sections:
        Count = 2

        def __init__(self) -> None:
            self.values = {1: _Section(0, 1), 2: _Section(1, 40)}

        def __call__(self, index: int):
            return self.values[index]

    class _Document:
        def __init__(self) -> None:
            self.Sections = _Sections()
            self.requested_range: tuple[int, int] | None = None

        def Range(self, start: int, end: int):
            self.requested_range = (start, end)
            return _Range(start, end)

    document = _Document()

    destination = gateway_module._prepare_customer_body_destination(document)

    assert document.Sections(1).Range.deleted is False
    assert document.Sections(2).Range.deleted is True
    assert document.Sections(2).Range.End == 39
    assert document.requested_range == (1, 1)
    assert (destination.Start, destination.End) == (1, 1)


def test_section_normalization_preserves_template_headers_and_two_section_geometry() -> None:
    class _HeaderOrFooterRange:
        @property
        def FormattedText(self):
            return None

        @FormattedText.setter
        def FormattedText(self, _value) -> None:
            raise AssertionError("template header/footer content must not be replaced")

    class _HeaderOrFooter:
        def __init__(self) -> None:
            self.LinkToPrevious = False
            self.Range = _HeaderOrFooterRange()

    class _Collection:
        def __init__(self) -> None:
            self.values = {kind: _HeaderOrFooter() for kind in (1, 2, 3)}

        def __call__(self, kind: int):
            return self.values[kind]

    class _PageSetup:
        def __init__(self, *, left: int, right: int, title: bool) -> None:
            self.SectionStart = 0
            self.OddAndEvenPagesHeaderFooter = False
            self.DifferentFirstPageHeaderFooter = title
            self.TopMargin = 100
            self.BottomMargin = 100
            self.LeftMargin = left
            self.RightMargin = right
            self.HeaderDistance = 20
            self.FooterDistance = 20
            self.PageHeight = 1000
            self.PageWidth = 800
            self.writes = []

        def __setattr__(self, name, value):
            if hasattr(self, "writes"):
                self.writes.append(name)
            super().__setattr__(name, value)

    class _Section:
        def __init__(self, *, left: int, right: int, title: bool) -> None:
            self.PageSetup = _PageSetup(left=left, right=right, title=title)
            self.Headers = _Collection()
            self.Footers = _Collection()

    class _Sections:
        Count = 2

        def __init__(self, values: dict[int, _Section]) -> None:
            self.values = values

        def __call__(self, index: int):
            return self.values[index]

    target = type("Document", (), {})()
    target.Sections = _Sections(
        {
            1: _Section(left=999, right=999, title=False),
            2: _Section(left=999, right=999, title=False),
        }
    )
    template = type("Document", (), {})()
    template.Sections = _Sections(
        {
            1: _Section(left=1008, right=1008, title=True),
            2: _Section(left=720, right=720, title=True),
        }
    )

    gateway_module._restore_customer_section_geometry(target, template)

    assert target.Sections(1).PageSetup.LeftMargin == 1008
    assert target.Sections(2).PageSetup.LeftMargin == 720
    assert target.Sections(2).PageSetup.RightMargin == 720
    assert target.Sections(1).PageSetup.DifferentFirstPageHeaderFooter is True
    assert target.Sections(2).PageSetup.DifferentFirstPageHeaderFooter is True
    for index in (1, 2):
        setup = target.Sections(index).PageSetup
        assert set(setup.writes) == {"DifferentFirstPageHeaderFooter", "LeftMargin", "RightMargin"}
        setup.writes.clear()

    gateway_module._restore_customer_section_geometry(target, template)
    assert all(not target.Sections(index).PageSetup.writes for index in (1, 2))


@pytest.mark.parametrize("odd_even", [False, True])
def test_field_refresh_updates_only_active_header_footer_fields_once(odd_even):
    events = []

    class _Fields:
        def __init__(self, name, count=1):
            self.name = name
            self.Count = count

        def Update(self):
            events.append(self.name)

    class _Story:
        def __init__(self, fields, *, exists=True, linked=False):
            self.Exists = exists
            self.LinkToPrevious = linked
            self.fields = fields
            self.range_reads = 0

        @property
        def Range(self):
            self.range_reads += 1
            return SimpleNamespace(Fields=self.fields)

    shared_footer = _Fields("primary footer")
    shared_even = _Fields("even header")
    inherited_first = _Fields("inherited first-page header")
    first_header_source = _Story(inherited_first, exists=False)
    no_fields = _Story(_Fields("fieldless primary header", count=0))
    no_footer = _Story(_Fields("missing even footer"), exists=False)
    disabled_first_footer = _Story(_Fields("disabled first-page footer"))

    def section(first_page, headers, footers):
        return SimpleNamespace(
            PageSetup=SimpleNamespace(
                DifferentFirstPageHeaderFooter=first_page, OddAndEvenPagesHeaderFooter=odd_even,
            ),
            Headers=_WordCollection(headers),
            Footers=_WordCollection(footers),
        )

    earlier = section(False, [no_fields, first_header_source, _Story(shared_even)],
                      [_Story(shared_footer), disabled_first_footer, no_footer])
    later = section(True, [_Story(_Fields("second primary header")), _Story(inherited_first, linked=True),
                           _Story(shared_even, linked=True)],
                    [_Story(shared_footer, linked=True), _Story(_Fields("second first-page footer")),
                     _Story(_Fields("linked missing even footer"), exists=False, linked=True)])
    document = SimpleNamespace(
        Fields=_Fields("body"),
        Sections=_WordCollection([earlier, later]),
        Repaginate=lambda: events.append("paginate"),
    )

    gateway_module._refresh_customer_fields(document)

    assert events[0] == "paginate"
    expected_updates = ["primary footer", "second primary header", "inherited first-page header",
                        "second first-page footer"]
    if odd_even:
        expected_updates.append("even header")
    assert sorted(events[1:]) == sorted(expected_updates)
    assert first_header_source.range_reads == disabled_first_footer.range_reads == no_footer.range_reads == 0


def test_continuation_header_report_number_uses_bold_arial_10_point_font() -> None:
    class _Font:
        Name = None
        Size = None
        Bold = None

    class _Range:
        def __init__(self, start: int, end: int) -> None:
            self.Start = start
            self.End = end
            self.Text = ""
            self.Font = _Font()
            self.duplicates: list[_Range] = []

        @property
        def Duplicate(self):
            duplicate = _Range(self.Start, self.End)
            self.duplicates.append(duplicate)
            return duplicate

    class _Cell:
        def __init__(self) -> None:
            self.Range = _Range(start=400, end=430)

    class _Table:
        def __init__(self) -> None:
            self.cell = _Cell()

        def Cell(self, row: int, column: int):
            assert (row, column) == (1, 1)
            return self.cell

    table = _Table()

    gateway_module._set_continuation_report_number(
        table,
        "DL-2026-07-013-CR",
    )

    assert table.cell.Range.Text == "Report No. DL-2026-07-013-CR"
    report_number = table.cell.Range.duplicates[-1]
    assert (report_number.Start, report_number.End) == (411, 428)
    assert report_number.Font.Name == "Arial"
    assert report_number.Font.Size == 10
    assert report_number.Font.Bold is True


def test_customer_revision_note_is_left_aligned(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Format:
        Alignment = 1

    class _Paragraph:
        Format = _Format()

    class _Paragraphs:
        def __call__(self, index: int):
            assert index == 1
            return _Paragraph()

    note = type("Range", (), {"Paragraphs": _Paragraphs()})()
    monkeypatch.setattr(gateway_module, "_find_text", lambda *_args, **_kwargs: note)

    gateway_module._left_align_customer_revision_note(object())

    assert note.Paragraphs(1).Format.Alignment == 0


def _minimal_document(path: Path, *, customer: bool) -> None:
    document = Document()
    document.sections[0].different_first_page_header_footer = True
    header = document.sections[0].first_page_header
    table = header.add_table(rows=5, cols=3, width=1)
    table.cell(0, 1).text = "CUSTOMER TEST REPORT" if customer else "LABORATORY TEST REPORT"
    table.cell(2, 0).text = "DL-001-CR" if customer else "DL-001"
    for heading in (
        "PURPOSE",
        "CONCLUSIONS",
        "SAMPLE DESCRIPTION",
        "TEST DESCRIPTION",
        "TEST METHODS/REQUIREMENTS",
        "TEST RESULTS",
        "REVISION RECORD",
    ):
        document.add_paragraph(heading)
    document.save(path)


@pytest.mark.parametrize("heading", ["7. EQUIPMENT", "7. EQUIPMENTS", "4. TEST SEQUENCES", "1. Purpose", "1. PURPSOE", "7. EQUIPMNETS"])
def test_reads_heading_variants_without_changing_the_text(heading):
    document = Document()
    document.add_paragraph(heading)
    number = int(heading[0])
    canonical = {7: "EQUIPMENTS", 4: "TEST DESCRIPTION", 1: "PURPOSE"}[number]
    _, text = gateway_module._lookup_heading(_WordDocument(document), number, canonical)
    assert text == heading
    assert document.paragraphs[0].text == heading


def test_numbered_section_precedes_unnumbered_subheading_and_ignores_a_contents_entry():
    document = Document()
    document.add_paragraph("6. TEST RESULTS")
    document.add_paragraph("Contents end")
    document.add_paragraph("6. TEST RESULT")
    document.add_paragraph("TEST RESULTS")
    word = _WordDocument(document)
    word.TablesOfContents = _WordCollection([SimpleNamespace(Range=word.Range(0, len("6. TEST RESULTS\r")))])
    matched, text = gateway_module._lookup_heading(word, 6, "TEST RESULTS")
    assert text == "6. TEST RESULT"
    assert matched.Start == len("6. TEST RESULTS\rContents end\r")


def test_heading_lookup_leaves_a_nonadvancing_word_find_and_checks_the_next_heading_term(monkeypatch):
    document = Document()
    document.add_paragraph("6. TEST RESULTS")
    document.add_paragraph("Contents end")
    document.add_paragraph("6. TEST RESULT")
    word = _WordDocument(document)
    toc_end = len("6. TEST RESULTS\r")
    word.TablesOfContents = _WordCollection([SimpleNamespace(Range=word.Range(0, toc_end))])
    original_find = _WordRange.find
    repeated_hits = []

    def find(span):
        if span.Find.Text == "6. TEST RESULTS" and span.Start > 0:
            repeated_hits.append(span.Start)
            assert len(repeated_hits) == 1
            span.Start, span.End = 0, toc_end - 1
            return True
        return original_find(span)

    monkeypatch.setattr(_WordRange, "find", find)
    matched, text = gateway_module._lookup_heading(word, 6, "TEST RESULTS")

    assert repeated_hits
    assert text == "6. TEST RESULT"
    assert matched.Start == len("6. TEST RESULTS\rContents end\r")


def test_saved_draft_finds_purpose_in_a_content_control_and_lists_only_missing_sections(tmp_path, monkeypatch):
    from docx.oxml import OxmlElement
    source, template, output = (tmp_path / name for name in ("source.docx", "template.docx", "draft.docx"))
    _minimal_document(source, customer=False)
    _minimal_document(template, customer=True)
    def generate(_source, target):
        draft = Document(target)
        purpose = draft.paragraphs[0]._p
        control = OxmlElement("w:sdt")
        content = OxmlElement("w:sdtContent")
        purpose.addprevious(control)
        control.append(content)
        content.append(purpose)
        missing = next(p._p for p in draft.paragraphs if p.text == "CONCLUSIONS")
        deleted = OxmlElement("w:del")
        missing.addprevious(deleted)
        deleted.append(missing)
        draft.add_paragraph("A discussion of CONCLUSIONS is not a heading.")
        draft.save(target)
    monkeypatch.setattr(gateway_module, "_generate_with_word", generate)
    CustomerReportDocumentGateway().generate_customer_report(source_path=source, template_path=template, output_path=output)
    result = Document(output)
    lines = [p.text for p in result.paragraphs if "complete section" in p.text.lower()]
    assert len(lines) == 1 and "CONCLUSIONS" in lines[0]
    assert result.element.body.xpath(".//w:sdtContent//w:t")[0].text == "PURPOSE"

@pytest.mark.parametrize("heading", ["7. EQUIPMENT", "7. EQUIPMENTS", "7. TEST EQUIPMENT"])
def test_saved_customer_report_rejects_internal_equipment_in_either_spelling(tmp_path, heading):
    report = tmp_path / "draft.docx"
    _minimal_document(report, customer=True)
    document = Document(report)
    document.add_paragraph(heading)
    document.save(report)
    with pytest.raises(ValueError, match="internal-only sections"):
        gateway_module._audit_customer_report(report)


def test_merged_test_sequence_table_does_not_require_individually_addressable_word_rows():
    class MergedSequenceTable:
        Range = SimpleNamespace(Text="Test item\\rGroup A\\rGroup B")

        @property
        def Rows(self):
            raise AssertionError("Word cannot address rows of a vertically merged sequence matrix")

    assert not gateway_module._sanitize_sample_table(MergedSequenceTable())

def test_review_uses_actual_template_wording_and_highlights_differences(tmp_path):
    path = tmp_path / "draft.docx"
    _minimal_document(path, customer=True)
    draft = Document(path)
    draft.paragraphs[0].runs[0].text = "1. PURPSOE"
    draft.save(path)
    differences = gateway_module._heading_differences(
        {1: "1. PURPSOE", 4: "4. TEST SEQUENCES", 7: "7. EQUIPMENTS"},
        {4: "TEST SEQUENCES"}, {1: "PURPOSE", 4: "TEST DESCRIPTION", 7: "EQUIPMENT"},
    )
    gateway_module._audit_customer_report(path, heading_differences=differences)
    draft = Document(path)
    highlighted = [r.text for p in draft.paragraphs for r in p.runs if r.font.highlight_color]
    assert "1. PURPSOE" in highlighted
    assert any("PURPSOE" in value and "PURPOSE" in value for value in highlighted)
    assert any("EQUIPMENTS" in value and "EQUIPMENT" in value and "E-3707" in value for value in highlighted)
    assert not any("TEST SEQUENCES" in value for value in highlighted)
    assert not any("Complete section 1" in p.text for p in draft.paragraphs)


def test_unreadable_optional_reference_marks_fallback_without_claiming_template_wording(tmp_path, monkeypatch):
    source, template, output = (tmp_path / name for name in ("source.docx", "E-4515.docx", "draft.docx"))
    _minimal_document(source, customer=False)
    _minimal_document(template, customer=True)
    with ZipFile(tmp_path / "E-3707_H.docx", "w") as broken:
        broken.writestr("word/document.xml", "<broken/>")
    monkeypatch.setattr(gateway_module, "_generate_with_word", lambda *_args: ([], {7: "EQUIPMENT"}, "DL-001-CR"))
    CustomerReportDocumentGateway().generate_customer_report(source_path=source, template_path=template, output_path=output)
    highlighted = [r.text for p in Document(output).paragraphs for r in p.runs if r.font.highlight_color]
    assert any("template wording unavailable" in t and '"EQUIPMENT"' in t for t in highlighted)
