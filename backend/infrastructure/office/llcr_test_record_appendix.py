"""Render traceable resistance runs inside the template-backed Test Record."""

from docx.oxml import OxmlElement
from docx.shared import Pt

from backend.domain.llcr_record_results import (
    CrRecordReading, LlcrRecordReading, LlcrRecordResults, LlcrRecordRun, LlcrRecordStep,
)


_STATUS = {
    "pass": "Pass",
    "fail": "Fail",
    "not_measured": "Not measured",
    "missing_data": "Missing data",
    "review_required": "Review required",
}


def resistance_remark(metric: str, step: LlcrRecordStep) -> str:
    return f"{metric}: {_STATUS[step.status]}. See {metric} evidence."


def append_resistance_evidence(document, metric: str, results: LlcrRecordResults) -> None:
    document.add_page_break()
    _heading(document, f"{metric} evidence", 15)
    document.add_paragraph(
        f"LTR {results.ltr_number or '—'} · Matrix revision {results.matrix_revision} ({results.matrix_id})"
    )
    document.add_paragraph(f"{metric} evidence fingerprint {results.fingerprint}")
    for warning in results.warnings:
        document.add_paragraph(warning)

    for step in results.steps:
        _heading(document, f"{step.group_label} · Step {step.step_token}", 12)
        status = _STATUS[step.status]
        document.add_paragraph(f"{status}. {step.message}".strip() if step.message else status)
        if step.current is not None:
            _append_run(document, metric, step.current, "Current")
        for run in step.history:
            _append_run(document, metric, run, "Historical")


def _heading(document, text: str, points: int) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.keep_with_next = True
    paragraph.paragraph_format.space_before = Pt(7)
    run = paragraph.add_run(text)
    run.bold = True
    run.font.size = Pt(points)


def _append_run(document, metric: str, run: LlcrRecordRun, disposition: str) -> None:
    round_label = "Retest" if run.completion_id else "Review"
    quantity = "ΔR" if run.quantity == "delta" else "Resistance"
    _heading(document, f"{disposition} {round_label} · {_STATUS.get(run.verdict, run.verdict)} · {quantity}", 11)
    document.add_paragraph(
        f"Stage {run.stage} · Confirmed by {run.confirmed_by} · {run.confirmed_at} · Review revision {run.version}"
    )
    document.add_paragraph(f"Review request {run.request_id} · Block {run.review_id}")
    if run.completion_id:
        document.add_paragraph(f"Retest completion {run.completion_id}")
    if run.baseline_review_id:
        document.add_paragraph(f"Initial review {run.baseline_review_id}")
    if run.reason:
        document.add_paragraph(f"Review basis {run.reason}")
    document.add_paragraph(f"Original {run.source_file} · Source {run.source_id} · SHA-256 {run.source_sha256}")

    if not run.readings:
        document.add_paragraph("Per-point evidence needs review.")
        return
    table = document.add_table(rows=1, cols=6)
    if any(style.name == "Table Grid" for style in document.styles):
        table.style = "Table Grid"
    header = table.rows[0]
    header._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    measurement_header = "Measurement and calculation" if metric == "CR" else "Reading"
    labels = ("Sample", "Category / point", measurement_header, "Criterion", "Outcome", "Original cells")
    for cell, label in zip(header.cells, labels, strict=True):
        cell.paragraphs[0].add_run(label).bold = True
    for reading in run.readings:
        cells = table.add_row().cells
        values = _measurement_lines(reading, run.quantity)
        addresses = [f"{label}: {address}" for label, address in reading.source_cells if address]
        for cell, text in zip(
            cells,
            (reading.sample_id, f"{reading.category} / {reading.point_id}", "\n".join(values),
             reading.criterion, _STATUS.get(reading.outcome, reading.outcome),
             "\n".join(filter(None, (reading.sheet_name, *addresses)))),
            strict=True,
        ):
            cell.text = text


def _measurement_lines(reading: LlcrRecordReading, quantity: str) -> list[str]:
    if isinstance(reading, CrRecordReading):
        lines = [f"Resistance {reading.value} {reading.unit}",
                 f"Voltage drop {reading.raw_value} {reading.source_unit}"]
        if reading.specified_current_a is not None:
            lines.append(f"Specified current {reading.specified_current_a} A")
        if reading.source_specified_current_a is not None:
            lines.append(f"Source specified current {reading.source_specified_current_a} A")
        if reading.actual_current_a is not None:
            lines.append(f"Measured current {reading.actual_current_a} A")
        if reading.bulk_voltage is not None:
            lines.append(f"Bulk correction {reading.bulk_voltage} {reading.source_unit}")
        if reading.calculation:
            lines.append(f"Calculation {reading.calculation}")
        return lines
    lines = [f"{reading.value} {reading.unit}"]
    if reading.raw_value:
        lines.append(f"Raw {reading.raw_value} {reading.source_unit}".rstrip())
    if reading.corrected_value is not None and quantity == "delta":
        lines.append(f"Corrected {reading.corrected_value} {reading.unit}")
    if reading.baseline_value is not None:
        lines.append(f"Initial {reading.baseline_value} {reading.unit}")
    return lines
