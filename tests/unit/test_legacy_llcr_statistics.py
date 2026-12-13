"""An old Summary must agree with the readings before a Word update or adoption."""
from dataclasses import replace
from decimal import Decimal

import pytest
from docx import Document

from backend.application.current_report_update_service import (
    CurrentReportUpdateError, CurrentReportUpdateService,
)
from backend.application.matrix_result_intent import llcr_dataset_issue
from backend.application.report_authoring.llcr_projection import dataset_sha256
from backend.domain.result_dataset_models import LlcrDatasetPayload
from backend.infrastructure.files.report_publication_gateway import ReportPublicationGateway
from backend.infrastructure.office.report_authoring import llcr_dataset_adoption
from backend.infrastructure.office.test_report_document_gateway import (
    TestReportDocumentGateway as ReportGateway,
)
from tests.unit.test_current_report_update_service import (
    _MatrixStore, _ReportStore, _WorkspaceStore, _report_revision,
)
from tests.unit.test_result_dataset_repository import _dataset
from tests.unit.test_test_report_document_gateway import (
    _appendix_a_table, _build_template, _report, _result_tables,
)


@pytest.fixture(params=["connlab-llcr-macro-v1", "connlab-llcr-macro-v2"])
def legacy(request):
    old = _dataset("dataset-1", 1)
    item = old.payload.entries[0]
    first = item.measurements[0]
    second = replace(first, sample_index=2, source_cell="L10", value=Decimal("0.202"),
                     raw_value=None, raw_source_cell="")
    entry = replace(item, requirement="Initial ≤0.25mΩ", measurements=(first, second),
                    summary_max=Decimal("0.202"), summary_average=Decimal("0.200"))
    summary = replace(old.payload.summary_rows[0], group_label="Group 1",
                      summary_max=entry.summary_max, summary_average=entry.summary_average,
                      summary_stdev=Decimal("0.099"))
    return replace(old, parser_profile_version=request.param,
                   payload=LlcrDatasetPayload((entry,), (summary,)))


def _with_stdev(dataset, value):
    summary = replace(dataset.payload.summary_rows[0], summary_stdev=value)
    return replace(dataset, payload=replace(dataset.payload, summary_rows=(summary,)))


@pytest.fixture
def draft(tmp_path):
    source = tmp_path / "draft.docx"
    ReportGateway().generate(template_path=_build_template(tmp_path / "template.docx"),
                             output_path=source, report=_report())
    return source


def test_stale_stdev_blocks_current_report_preview(legacy, draft):
    service = CurrentReportUpdateService(
        workspace_store=_WorkspaceStore(None),
        report_store=_ReportStore((_report_revision(draft),), (legacy,)),
        confirmed_matrix_store=_MatrixStore("matrix-1", 3),
        llcr_writer=ReportGateway(),
        files=ReportPublicationGateway(),
    )
    with pytest.raises(CurrentReportUpdateError, match="Group 1 Step 2.*Stdev.*reimport"):
        service.preview_llcr_update(project_id="P1", dataset_id=legacy.dataset_id)


def test_stale_stdev_blocks_direct_word_write_preview_and_adoption(legacy, draft, tmp_path):
    original, digest = draft.read_bytes(), dataset_sha256(legacy)
    output = tmp_path / "updated.docx"
    gateway = ReportGateway()
    with pytest.raises(ValueError, match="Stdev"):
        gateway.synchronize_llcr_results(source_path=draft, output_path=output, dataset=legacy)
    with pytest.raises(ValueError, match="Stdev"):
        gateway.preview_llcr_results(source_path=draft, dataset=legacy)
    with pytest.raises(ValueError, match="Stdev"):
        llcr_dataset_adoption.inspect(draft, legacy)
    assert not output.exists()
    assert draft.read_bytes() == original
    assert dataset_sha256(legacy) == digest
    assert legacy.payload.summary_rows[0].summary_stdev == Decimal("0.099")


@pytest.mark.parametrize("cached", [True, False])
def test_consistent_or_absent_summary_uses_sample_stdev_in_appendix(legacy, draft, tmp_path, cached):
    # sqrt(0.000008) rounded within spreadsheet noise, before display rounding.
    dataset = _with_stdev(legacy, Decimal("0.002828427125"))
    if not cached:
        dataset = replace(dataset, payload=LlcrDatasetPayload(dataset.payload.entries))
    assert not llcr_dataset_issue(None, dataset)
    output = tmp_path / "updated.docx"
    ReportGateway().synchronize_llcr_results(source_path=draft, output_path=output, dataset=dataset)
    document = Document(output)
    assert _result_tables(document)[0].cell(2, 4).text == "Initial ≤0.202mΩ"
    assert [cell.text for cell in _appendix_a_table(document).rows[2].cells[2:]] == [
        "0.198", "0.202", "0.200", "0.003",
    ]
    assert legacy.payload.summary_rows[0].summary_stdev == Decimal("0.099")


@pytest.mark.parametrize("value", ["0.002", "0.002828427126", "0.003", "NaN", "Infinity"])
def test_population_stdev_outside_tolerance_or_unusable_values_are_rejected(legacy, value):
    issue = llcr_dataset_issue(None, _with_stdev(legacy, Decimal(value)))
    assert issue and "Stdev" in issue


def test_single_reading_requires_zero_stdev(legacy, draft, tmp_path):
    single = replace(_dataset("dataset-1", 1), parser_profile_version=legacy.parser_profile_version)
    entry = replace(single.payload.entries[0], requirement=legacy.payload.entries[0].requirement)
    single = replace(single, payload=replace(single.payload, entries=(entry,)))
    assert not llcr_dataset_issue(None, single)
    output = tmp_path / "single.docx"
    ReportGateway().synchronize_llcr_results(source_path=draft, output_path=output, dataset=single)
    assert _appendix_a_table(Document(output)).cell(2, 5).text == "0.000"
    issue = llcr_dataset_issue(None, _with_stdev(single, Decimal("0.010")))
    assert issue and "Stdev" in issue


def test_coincident_stale_entry_and_summary_do_not_override_the_readings(legacy):
    old = _with_stdev(legacy, Decimal("0.002828427125"))
    entry = replace(old.payload.entries[0], summary_max=Decimal("0.199"))
    summary = replace(old.payload.summary_rows[0], summary_max=entry.summary_max)
    issue = llcr_dataset_issue(None, replace(old, payload=LlcrDatasetPayload((entry,), (summary,))))
    assert issue and "Summary" in issue


def test_no_summary_keeps_legacy_visibility_but_unverified_body_cannot_reach_word(legacy, draft, tmp_path):
    entry = replace(legacy.payload.entries[0], summary_max=Decimal("0.199"))
    changed = replace(legacy, payload=LlcrDatasetPayload((entry,)))
    # Coverage needs to show the changed revision and invalidate the applied status.
    assert not llcr_dataset_issue(None, changed)
    original = draft.read_bytes()
    output = tmp_path / "changed.docx"
    with pytest.raises(ValueError, match="Summary max"):
        ReportGateway().synchronize_llcr_results(source_path=draft, output_path=output, dataset=changed)
    with pytest.raises(ValueError, match="Summary max"):
        llcr_dataset_adoption.inspect(draft, changed)
    assert draft.read_bytes() == original and not output.exists()


def test_v2_original_stage_label_does_not_exempt_stdev_from_word_validation(legacy, draft):
    entry = replace(legacy.payload.entries[0], stage="delta", stage_label="Final LLCR")
    summary = replace(legacy.payload.summary_rows[0], stage_label="Final")
    old = replace(legacy, payload=LlcrDatasetPayload((entry,), (summary,)))
    # Matrix-based selection always needs explicit quantity evidence.
    assert "quantity" in llcr_dataset_issue(None, old)
    expected = "Stdev" if legacy.parser_profile_version.endswith("v2") else "quantity"
    with pytest.raises(ValueError, match=expected):
        ReportGateway().preview_llcr_results(source_path=draft, dataset=old)


def test_unreliable_statistics_or_ambiguous_stage_require_reimport(legacy):
    valid = _with_stdev(legacy, Decimal("0.002828427125"))
    entry, summary = valid.payload.entries[0], valid.payload.summary_rows[0]
    invalid = replace(entry.measurements[0], value=Decimal("NaN"))
    for payload in (
        LlcrDatasetPayload((entry,), (replace(summary, summary_stdev=None),)),
        LlcrDatasetPayload((replace(entry, measurements=(invalid,)),), (summary,)),
        LlcrDatasetPayload((entry,), (summary, replace(summary, source_row=4))),
        LlcrDatasetPayload((entry,), (replace(summary, stage_label="Final LLCR"),)),
    ):
        issue = llcr_dataset_issue(None, replace(valid, payload=payload))
        assert issue and "reimport" in issue.lower()


@pytest.mark.parametrize("field,noise", [
    ("summary_min", "-1e-14"), ("summary_max", "1e-14"),
    ("summary_average", "1e-14"), ("summary_stdev", "1e-14"),
])
def test_sub_tolerance_noise_cannot_change_any_displayed_statistic(legacy, field, noise):
    center = Decimal("0.2005" if field == "summary_average" else "0.2000")
    spread = Decimal("0.0025")
    values = (center - spread, center, center + spread)
    entry = legacy.payload.entries[0]
    readings = tuple(replace(entry.measurements[0], value=v, sample_index=i) for i, v in enumerate(values, 1))
    entry = replace(entry, measurements=readings, summary_min=values[0],
                    summary_average=center, summary_max=values[-1])
    row = replace(legacy.payload.summary_rows[0], summary_min=values[0], summary_average=center,
                  summary_max=values[-1], summary_stdev=spread)
    expected = getattr(row, field)
    for change, conflict in ((Decimal(noise), True), (-Decimal(noise), False)):
        cached = expected + change
        assert (f"{cached:.3f}" != f"{expected:.3f}") == conflict
        summary = replace(row, **{field: cached})
        dataset = replace(legacy, payload=LlcrDatasetPayload((entry,), (summary,)))
        assert bool(llcr_dataset_issue(None, dataset)) == conflict
