from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest
from docx import Document
from docx.opc.part import Part
from docx.opc.packuri import PackURI
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from lxml import etree
from openpyxl import load_workbook

from backend.infrastructure.office.customer_content_review import inspect_document, prepare_document


def add_table(doc, values):
    table = doc.add_table(rows=0, cols=len(values[0]))
    for row in values:
        for cell, value in zip(table.add_row().cells, row, strict=True):
            cell.text = value
    return table


def test_one_review_controls_only_the_ambiguous_sample_and_public_material_labels(tmp_path):
    source, output = tmp_path / "internal.docx", tmp_path / "prepared.docx"
    doc = Document()
    doc.add_paragraph("3. SAMPLE DESCRIPTION")
    values = [
        ["Description", "Part #", "Contact Base Material", "Housing Material"],
        ["Board connector", "P1", "C11000", "PA66"],
        ["Soft busbar\nRed terminal", "P2", "C18150", "PA46HFX61S"],
        ["Fixture PCB", "P3", "Unclassified 123", "N/A"],
    ]
    add_table(doc, values)
    doc.add_paragraph("4. TEST DESCRIPTION")
    add_table(doc, values)
    doc.save(source)
    original = source.read_bytes()
    view = inspect_document(source)
    handle = BytesIO(original)
    handle.seek(11)
    assert inspect_document(handle) == view
    assert view["source_sha256"] == sha256(original).hexdigest()
    samples = {item["label"]: item["id"] for item in view["fields"] if item["kind"] == "sample"}
    assert list(samples) == ["Soft busbar Red terminal", "Fixture PCB"]
    assert [(row["description"], row["part_number"]) for row in view["samples"]] == [
        ("Board connector", "P1"), ("Soft busbar\nRed terminal", "P2"), ("Fixture PCB", "P3"),
    ]
    material = next(item for item in view["fields"] if item["kind"] == "material")
    assert material["depends_on"] == samples["Fixture PCB"]
    with pytest.raises(ValueError, match="choice|confirm|Choose"):
        prepare_document(source, output, {})
    assert not output.exists()
    prepare_document(handle, output, {samples["Soft busbar Red terminal"]: "keep", samples["Fixture PCB"]: "omit"},
                     expected_source_sha256=view["source_sha256"])
    prepared = Document(output)
    assert [[cell.text for cell in row.cells] for row in prepared.tables[0].rows[1:]] == [
        ["Board connector", "P1", "Copper Alloy", "High Temperature Resin"],
        ["Soft busbar\nRed terminal", "P2", "Copper Alloy", "High Temperature Resin"],
    ]
    assert [[cell.text for cell in row.cells] for row in prepared.tables[1].rows] == values
    assert source.read_bytes() == original


def test_temperature_retains_measured_maxima_for_each_condition_and_resolves_unknown_row(tmp_path):
    source, output = tmp_path / "internal.docx", tmp_path / "prepared.docx"
    doc = Document()
    doc.add_paragraph("6. TEST RESULTS")
    head = ["Applied current / A", "350", "450 (4 h)"]
    maximum = ["Max T-Rise", "19.9", "38.1"]
    doc.add_paragraph("Table 1: Temperature rise in still air (°C)")
    add_table(doc, [head, ["1# - T1", "14.0", "31.9"], ["3# Single Max", "19.9", "38.1"],
                    maximum, ["Avg of Max T-Rise", "15.2", "35.6"]])
    doc.add_paragraph("Table 2: Temperature rise in airflow (°C)")
    add_table(doc, [head, ["Probe A", "4.4", "9.5"], ["Probe B", "5.0", "11.0"],
                    ["Maximum allowed", "40", "45"]])
    doc.save(source)
    view = inspect_document(source)
    assert view["temperatures"][0]["rows"] == [maximum]
    [choice] = view["fields"]
    assert choice["kind"] == "temperature"
    assert len(choice["options"]) == 2
    selected = next(option for option in choice["options"] if "Probe B" in option["label"])
    prepare_document(source, output, {choice["id"]: selected["value"]})
    assert [[[c.text for c in r.cells] for r in t.rows] for t in Document(output).tables] == [
        [head, maximum], [head, ["Probe B", "5.0", "11.0"]]]


@pytest.mark.parametrize("preserve", [False, True])
def test_prepared_temperature_chart_contains_only_measured_maxima_and_preserves_tag(tmp_path, preserve):
    from backend.infrastructure.office.report_authoring.temperature_chart import C, R
    original = tmp_path / "working.docx"
    doc = Document()
    doc.add_paragraph("6. TEST RESULTS")
    tag = OxmlElement("w:sdt")
    props = OxmlElement("w:sdtPr")
    name = OxmlElement("w:tag")
    name.set(qn("w:val"), "connlab-report-result:run1")
    props.append(name)
    tag.append(props)
    content = OxmlElement("w:sdtContent")
    tag.append(content)
    doc.element.body.sectPr.addprevious(tag)
    content.append(doc.add_paragraph("Temperature rise (°C)")._p)
    content.append(add_table(doc, [["Measured rise / °C", "100 A", "200 A"], ["Channel 1", "6", "9"],
                                   ["Max", "7.1", "10.2"], ["Avg of Max", "6.1", "9.1"]])._tbl)
    content.append(doc.add_paragraph("Avg of Max fit: a=123.45")._p)
    raw = Part(PackURI("/word/embeddings/internal.xlsx"),
               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", b"private-raw-measurements")
    for index in range(3):
        drawing, chart = OxmlElement("w:drawing"), OxmlElement("c:chart")
        part = Part(PackURI(f"/word/charts/measurements{index}.xml"),
                    "application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
                    f'<c:chartSpace xmlns:c="{C}"><c:chart/></c:chartSpace>'.encode())
        part.relate_to(raw, R + "/package")
        part.relate_to("file:///private-original.xlsx", R + "/externalLinkPath", is_external=True)
        chart.set(qn("r:id"), doc.part.relate_to(part, R + "/chart"))
        drawing.append(chart)
        paragraph = doc.add_paragraph()
        paragraph.add_run()._r.append(drawing)
        # One chart precedes the table and two follow it in the same report region.
        if index == 0:
            content.insert(1, paragraph._p)
        else:
            content.append(paragraph._p)
    doc.save(original)
    prepared = prepare_document(original, tmp_path / "public.docx", {}, preserve_temperature_results=preserve)
    with ZipFile(prepared) as package:
        main = package.read("word/document.xml")
        assert b"connlab-report-result:run1" in main
        assert b"Channel 1" not in main and b"Avg of Max" not in main
        assert "word/embeddings/internal.xlsx" not in package.namelist()
        for index in range(3):
            assert b"private-original" not in package.read(f"word/charts/_rels/measurements{index}.xml.rels")
            data = etree.fromstring(package.read(f"word/charts/measurements{index}.xml"))
            assert len(data.findall(f".//{{{C}}}ser")) == 1
            assert [float(n.text) for n in data.findall(f".//{{{C}}}yVal//{{{C}}}v")] == [7.1, 10.2]
        embeds = [n for n in package.namelist() if n.endswith(".xlsx")]
        assert len(embeds) == 3
        for embed in embeds:
            book = load_workbook(BytesIO(package.read(embed)), data_only=True)
            assert list(book.active.values)[1:] == [(100, 7.1, "100 A"), (200, 10.2, "200 A")]
            book.close()


def _review_and_prepare(source, output, entry):
    if entry in {"tools", "registered"}:
        from backend.application.customer_download_inputs import CustomerDownloadInputs
        from backend.infrastructure.files.customer_report_choices import CustomerReportChoices

        class DownloadJob:
            def start(self, *, source_path, **kwargs):
                output.write_bytes(source_path.read_bytes())
                return {"operation_id": "reviewed"}

        inputs = CustomerDownloadInputs(inspect_document, prepare_document)
        choices = CustomerReportChoices(output.parent / "choices")
        scope = "tools" if entry == "tools" else "project:P1"
        review = inputs.inspect(BytesIO(source.read_bytes()), output.name, choices, scope, output.parent)
        inputs.generate(review["input_id"], {}, source, DownloadJob())
    else:
        from backend.infrastructure.office.report_authoring.customer_copy import CustomerReportCopy

        class WordBoundary:
            def generate_customer_report(self, *, source_path, output_path, **kwargs):
                output_path.write_bytes(source_path.read_bytes())

        adapter = CustomerReportCopy(converter=WordBoundary(), template=lambda: source)
        review = adapter.inspect_content(source, select_samples=True)
        adapter.generate_reviewed(source, output, [], {}, review["source_sha256"], select_samples=True)
    return review["temperatures"][-1]


@pytest.mark.parametrize("entry", ["tools", "registered", "project"])
def test_numbered_thermocouple_template_keeps_complete_table_in_source_order(tmp_path, entry):
    source, output = tmp_path / "internal.docx", tmp_path / "public.docx"
    doc = Document()
    doc.add_paragraph("6. TEST RESULTS")
    doc.add_paragraph("Table-1: Temperature Rise Measurements (Unit: °C)")
    values = [["Applied current / A", "316", "450\n(4hrs duration)"]]
    for sample in range(1, 4):
        values.extend([[f"{sample}# - T {channel}", "18.4", "34.1"] for channel in range(1, 5)])
        values.append([f"{sample}# Single Max", "18.4", "34.1"])
    values.extend([["Max T-Rise", "18.4", "34.1"], ["Avg of max T-Rise on each sample", "18.4", "34.1"]])
    add_table(doc, values)
    doc.save(source)
    result = _review_and_prepare(source, output, entry)
    assert result["rows"] == values[1:]
    assert [[c.text for c in row.cells] for row in Document(output).tables[0].rows] == values


@pytest.mark.parametrize("entry", ["tools", "registered", "project"])
@pytest.mark.parametrize("zero_reading", ["0.0", "1.2"])
def test_configured_temperature_summary_omits_only_empty_origin_column(tmp_path, entry, zero_reading):
    source, output = tmp_path / "internal.docx", tmp_path / "public.docx"
    doc = Document()
    doc.add_paragraph("6. TEST RESULTS")
    doc.add_paragraph("Table-2: Summary of Temperature Rise Measurements (Unit: °C)")
    header = ["Sample Config.", "Applied current/A", "0.0", "226", "450 (4 hours duration)"]
    summary = [["", f"#{n} Max T-Rise", zero_reading, "8.8", "35.3"] for n in range(1, 4)]
    summary += [["", "Max T-rise", zero_reading, "8.8", "35.3"],
                ["", "Avg of max t-rise on each sample", zero_reading, "8.8", "35.3"]]
    table = add_table(doc, [header, ["Group C", "1-T1", zero_reading, "5.7", "20.1"], *summary])
    table.cell(1, 0).merge(table.cell(6, 0))
    doc.save(source)
    view = _review_and_prepare(source, output, entry)
    expected = [[row[1], *row[3 if zero_reading == "0.0" else 2:]] for row in [header, *summary]]
    assert [view["headers"], *view["rows"]] == expected
    assert [[c.text for c in row.cells] for row in Document(output).tables[0].rows] == expected


@pytest.mark.parametrize("entry", ["tools", "registered", "project"])
def test_multiple_configurations_cannot_be_flattened_into_one_summary(tmp_path, entry):
    source, output = tmp_path / "internal.docx", tmp_path / "public.docx"
    doc = Document()
    doc.add_paragraph("6. TEST RESULTS")
    doc.add_paragraph("Temperature Rise Measurements")
    add_table(doc, [["Sample Config.", "Applied current/A", "226", "450"],
                    ["Group B", "Max T-rise", "6", "20"], ["Group C", "Max T-rise", "8", "35"]])
    doc.save(source)
    with pytest.raises(ValueError, match="Each sample configuration"):
        _review_and_prepare(source, output, entry)
    assert not output.exists()


@pytest.mark.parametrize("label", ["1# - T 5", "Private channel"])
def test_unknown_layout_does_not_disclose_internal_rows(tmp_path, label):
    source, output = tmp_path / "internal.docx", tmp_path / "public.docx"
    doc = Document()
    doc.add_paragraph("6. TEST RESULTS")
    doc.add_paragraph("Table-1: Temperature Rise Measurements (Unit: °C)")
    header = ["Applied current / A", "350", "450"]
    maximum = ["Max T-Rise", "15", "25"]
    probes = [[f"1# - T {i}", "14", "24"] for i in range(1, 4)]
    average = ["Avg of max T-Rise on each sample", "15", "25"]
    add_table(doc, [header, *probes, [label, "15", "25"], ["1# Single Max", "15", "25"], maximum, average])
    doc.save(source)
    _review_and_prepare(source, output, "project")
    assert [[c.text for c in row.cells] for row in Document(output).tables[0].rows] == [header, maximum, average]


@pytest.mark.parametrize("entry", ["tools", "registered", "project"])
def test_customer_copy_preserves_temperature_summary_and_original_curves(tmp_path, entry):
    from backend.infrastructure.office.report_authoring.temperature_chart import C, R

    source, target = tmp_path / "internal.docx", tmp_path / "public.docx"
    doc = Document()
    doc.add_paragraph("6. TEST RESULTS")
    doc.add_paragraph("Table 1: Temperature rise (°C)")
    header = ["Applied current / A", "350", "450"]
    summary = [
        ["#1 Max T-Rise", "12", "21"],
        ["#2 Max T-Rise", "14", "23"],
        ["#3Max T-Rise", "15", "25"],
        ["Max T-Rise", "15", "25"],
        ["Avg of Max T-Rise on each sample", "13.7", "23"],
    ]
    add_table(doc, [header, ["#1 - T1", "10", "18"], *summary])
    chart = f'<c:chartSpace xmlns:c="{C}" xmlns:r="{R}"><c:chart><c:plotArea><c:scatterChart>'
    for name, value in [("Maximum", 25), ("Average", 23)]:
        chart += (
            f'<c:ser><c:tx><c:v>{name}</c:v></c:tx><c:yVal><c:numRef>'
            f'<c:f>Sheet1!B2</c:f><c:numCache><c:ptCount val="1"/>'
            f'<c:pt idx="0"><c:v>{value}</c:v></c:pt></c:numCache></c:numRef></c:yVal></c:ser>'
        )
    chart += '</c:scatterChart></c:plotArea></c:chart><c:externalData r:id="rId1"/></c:chartSpace>'
    chart_path = "word/charts/original.xml"
    part = Part(PackURI("/" + chart_path), "application/vnd.openxmlformats-officedocument.drawingml.chart+xml",
                chart.encode())
    workbook = Part(PackURI("/word/embeddings/internal.xlsx"),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", b"raw-data")
    part.relate_to(workbook, R + "/package")
    drawing, element = OxmlElement("w:drawing"), OxmlElement("c:chart")
    element.set(qn("r:id"), doc.part.relate_to(part, R + "/chart"))
    drawing.append(element)
    doc.add_paragraph().add_run()._r.append(drawing)
    doc.save(source)

    view = _review_and_prepare(source, target, entry)
    assert view["rows"] == summary
    table = Document(target).tables[0]
    assert [[cell.text for cell in row.cells] for row in table.rows] == [header, *summary]
    with ZipFile(target) as package:
        updated = etree.fromstring(package.read(chart_path))
        assert updated.find(f".//{{{C}}}scatterChart") is not None
        assert [node.text for node in updated.findall(f".//{{{C}}}tx/{{{C}}}v")] == ["Maximum", "Average"]
        assert [node.text for node in updated.findall(f".//{{{C}}}yVal/{{{C}}}numLit/{{{C}}}pt/{{{C}}}v")] == ["25", "23"]
        assert "word/embeddings/internal.xlsx" not in package.namelist()
        assert not any("customer-max-" in name for name in package.namelist())


def test_authored_cycle_chart_and_duplicate_temperature_workbook_are_detached(tmp_path):
    from backend.infrastructure.office.report_authoring.temperature_chart import A, C, R

    source, target = tmp_path / "internal.docx", tmp_path / "public.docx"
    doc = Document()
    doc.add_paragraph("6. TEST RESULTS")

    def add_curve(name, title, data):
        xml = (
            f'<c:chartSpace xmlns:c="{C}" xmlns:a="{A}" xmlns:r="{R}"><c:chart>'
            f'<c:title><c:tx><c:rich><a:p><a:r><a:t>{title}</a:t></a:r></a:p></c:rich></c:tx></c:title>'
            '<c:plotArea><c:lineChart><c:ser><c:val><c:numRef><c:f>Sheet1!B2</c:f><c:numCache>'
            '<c:ptCount val="1"/><c:pt idx="0"><c:v>23</c:v></c:pt></c:numCache></c:numRef></c:val>'
            '</c:ser></c:lineChart></c:plotArea></c:chart><c:externalData r:id="rId1"/></c:chartSpace>'
        ).encode()
        part = Part(PackURI(f"/word/charts/{name}.xml"),
                    "application/vnd.openxmlformats-officedocument.drawingml.chart+xml", xml)
        book = Part(PackURI(f"/word/embeddings/{name}.xlsx"),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", data)
        part.relate_to(book, R + "/package")
        drawing, element = OxmlElement("w:drawing"), OxmlElement("c:chart")
        element.set(qn("r:id"), doc.part.relate_to(part, R + "/chart"))
        drawing.append(element)
        doc.add_paragraph().add_run()._r.append(drawing)
        return xml

    add_curve("voltage", "Voltage drop", b"private-temperature-data")
    add_curve("cycle", "Maximum Temperature Rise Measurement per 12hours", b"private-temperature-data")
    other = add_curve("other", "Current rise", b"different-workbook")
    doc.save(source)
    prepare_document(source, target, {}, preserve_temperature_results=True)
    with ZipFile(target) as package:
        for name in ("cycle", "voltage"):
            chart = etree.fromstring(package.read(f"word/charts/{name}.xml"))
            assert chart.find(f".//{{{C}}}externalData") is None
            assert chart.findtext(f".//{{{C}}}numLit/{{{C}}}pt/{{{C}}}v") == "23"
            assert f"word/embeddings/{name}.xlsx" not in package.namelist()
        assert package.read("word/charts/other.xml") == other
        assert package.read("word/embeddings/other.xlsx") == b"different-workbook"


def test_vertical_temperature_table_keeps_measured_maximum_and_its_condition(tmp_path):
    source = tmp_path / "measurements.docx"
    doc = Document()
    doc.add_paragraph("6. TEST RESULTS")
    doc.add_paragraph("Temperature rise by condition (°C)")
    add_table(doc, [["Test Condition", "Current / A", "TC 1", "Max Temperature Rise (°C)", "Allowed maximum"],
                    ["Still air", "100", "4.2", "5.2", "40"], ["Airflow", "100", "2.2", "3.2", "40"],
                    ["Limit", "100", "N/A", "45", "45"]])
    doc.save(source)
    prepared = prepare_document(source, tmp_path / "public.docx", {})
    assert [[c.text for c in row.cells] for row in Document(prepared).tables[0].rows] == [
        ["Test Condition", "Current / A", "Max Temperature Rise (°C)"],
        ["Still air", "100", "5.2"], ["Airflow", "100", "3.2"]]


def test_unknown_temperature_columns_offer_only_observed_readings_across_all_conditions(tmp_path):
    src = tmp_path / "internal.docx"
    doc = Document()
    doc.add_paragraph("Temperature rise (°C)")
    add_table(doc, [["Test Condition", "Reading A", "Reading B", "Average"],
                    ["Still air", "8", "10", "9"], ["Airflow", "3", "5", "4"]])
    doc.save(src)
    [field] = inspect_document(src)["fields"]
    assert [o["label"] for o in field["options"]] == ["Reading A", "Reading B"]
    upper = field["options"][1]
    assert upper["rows"] == [["Still air", "10"], ["Airflow", "5"]]
    out = prepare_document(src, tmp_path / "public.docx", {field["id"]: upper["value"]})
    assert [[c.text for c in r.cells] for r in Document(out).tables[0].rows[1:]] == upper["rows"]


def test_sample_table_without_material_columns_still_prompts_for_auxiliary_parts(tmp_path):
    path = tmp_path / "internal.docx"
    doc = Document()
    doc.add_paragraph("3. SAMPLE DESCRIPTION")
    add_table(doc, [["Description", "Part #"], ["Mounting PCBs", "P-1"], ["Test bus-bar", "P-2"]])
    doc.save(path)
    fields = inspect_document(path)["fields"]
    assert [f["label"] for f in fields] == ["Mounting PCBs", "Test bus-bar"]
    with pytest.raises(ValueError, match="changed"):
        prepare_document(path, tmp_path / "unused.docx", {}, expected_source_sha256="0" * 64)
    with pytest.raises(ValueError, match="choices"):
        prepare_document(path, tmp_path / "unused.docx", None)


def test_multirow_summary_headers_name_each_condition_without_changing_the_word_table(tmp_path):
    src = tmp_path / "internal.docx"
    doc = Document()
    doc.add_paragraph("2. CONCLUSIONS")
    t = add_table(doc, [["Test Condition", "", ""], ["", "at 100 A", "at 200 A"],
                        ["Still air", "2.4 °C", "6.9 °C"]])
    t.cell(0, 1).merge(t.cell(0, 2)).text = "Maximum T-Rise"
    doc.save(src)
    [table] = inspect_document(src)["temperatures"]
    assert table["headers"] == ["Test Condition", "Maximum T-Rise at 100 A", "Maximum T-Rise at 200 A"]
    assert table["rows"] == [["Still air", "2.4 °C", "6.9 °C"]]
    out = prepare_document(src, tmp_path / "public.docx", {})
    assert len(Document(out).tables[0].rows) == 3
