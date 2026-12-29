"""Comparison and selection for one request and one set of confirmed inputs."""

from collections import Counter
from dataclasses import asdict
from hashlib import sha256
import json

from backend.infrastructure.office.application_form_saved_package import parse_date_value
from backend.infrastructure.office.application_form_review_tables import row_identity
from backend.infrastructure.office.application_form_word_mapping import (
    APPLICATION_FORM_FIELD_LABELS, APPLICATION_FORM_LAB_FIELDS,
)


PARSED_NAMES = {
    "ltr_number": "lab_test_request_number", "requested_by": "requested_by",
    "location": "manufacturing_site", "test_sample_status": "sample_status",
    "test_item": "requested_testing_description", "sub_contract": "subcontract",
    "send_report_copies_to": "send_copies_recipients",
}
LAB_NAMES = {"project_leader": "assigned_personnel"}
ALIASES = {"requester", "manufacturing_site", "assigned_personnel"}
FIELD_KEYS = set(APPLICATION_FORM_FIELD_LABELS) - ALIASES
CONTROLLED = APPLICATION_FORM_LAB_FIELDS - ALIASES | {"ltr_number"}
DATE_KEYS = {"received_date", "estimated_completion_date", "request_date", "requested_completion_date"}


def matches(key, left, right):
    if left is None or right is None:
        return left is right
    if " ".join(left.split()).casefold() == " ".join(right.split()).casefold():
        return True
    if key in DATE_KEYS:
        left_date = parse_date_value(left)
        return left_date is not None and left_date == parse_date_value(right)
    return False


def parsed_values(parsed):
    values = {}
    for key in FIELD_KEYS:
        if key in APPLICATION_FORM_LAB_FIELDS:
            values[key] = getattr(parsed.lab_section, LAB_NAMES.get(key, key), None)
        else:
            values[key] = getattr(parsed, PARSED_NAMES.get(key, key), None)
    return values


def comparison(context, readable, parsed, samples, table_values):
    """Do not report equality for Word cells that could not be identified uniquely."""
    source = context["working_request"]
    fields = context["fields"]
    extracted = parsed_values(parsed)
    rows = []
    for key in APPLICATION_FORM_FIELD_LABELS:
        if key not in FIELD_KEYS or (key not in CONTROLLED and key not in fields
                                     and extracted[key] is None and not readable.get(key)):
            continue
        controlled = key in CONTROLLED
        actual = extracted[key] if key == "ltr_number" else readable.get(key)
        desired = fields.get(key)
        if key == "ltr_number" and actual is None:
            # E-3718 has an independent header writer and package read-back.
            actual = ""
        if actual is None:
            status = "unreadable"
        elif not desired:
            status = "no_confirmed_value"
        elif matches(key, actual, desired):
            status = "same"
        else:
            status = "different"
        selectable = status == "different"
        rows.append({
            "key": key, "label": APPLICATION_FORM_FIELD_LABELS[key][0].capitalize(),
            "word": actual if actual is not None else extracted[key], "connlab": desired,
            "state": status, "selectable": selectable,
            "recommended": selectable and (controlled or source.kind == "template"),
        })
    requirements = context.get("test_requirement_rows") or ()
    if source.kind != "template":
        rows.extend(_compare_editable_table_cells(table_values, samples, requirements))
    tables = _compare_tables(parsed, samples, requirements)
    token_payload = {
        "source": str(source.path), "identity": source.identity, "sha256": source.digest,
        "target": str(context["target"]), "target_absent": source.kind != "current",
        "facts": context["context_signature"], "rows": rows, "tables": tables,
    }
    token = sha256(json.dumps(token_payload, sort_keys=True, default=str).encode()).hexdigest()
    return {"token": token, "source": source.kind, "file_name": context["target"].name,
            "rows": rows, "tables": tables, "can_create": source.kind != "current"}


def _display_records(records, keys):
    return [" · ".join(str(record.get(key) or "") for key in keys) for record in records]


def _compare_editable_table_cells(table_values, samples, requirements):
    sources = {
        "sample": [(row_identity(sample.part_number), asdict(sample)) for sample in samples if sample.part_number],
        "test": [(row_identity(item.tests_to_be_performed), {"specification": item.applicable_specifications})
                 for item in requirements if item.tests_to_be_performed],
    }
    by_identity = {}
    for table, records in sources.items():
        counts = Counter(identity for identity, _ in records)
        by_identity[table] = {identity: record for identity, record in records if counts[identity] == 1}
    for key, cell in table_values.items():
        record = by_identity[cell["table"]].get(cell["identity"], {})
        desired = record.get(cell["column"])
        if desired is None or not str(desired).strip():
            continue
        desired = str(desired).strip()
        unchanged = matches(key, cell["value"], desired)
        yield {
            "key": key, "label": f"{cell['table'].capitalize()} row {cell['row']} · {cell['label']}",
            "word": cell["value"], "connlab": desired, "state": "same" if unchanged else "different",
            "selectable": not unchanged, "recommended": False,
        }


def _compare_tables(parsed, samples, requirements):
    # Selection is deferred where there is no unambiguous persisted row identity.
    sample_keys = ("product_name", "part_number", "revision", "lot_or_traceability", "material",
                   "plating", "lubricant", "housing_material", "quantity")
    word_samples = _display_records((asdict(value) for value in parsed.samples), sample_keys)
    connlab_samples = _display_records((asdict(value) for value in samples), sample_keys)
    word_requirements = [(item.test_to_be_performed, item.applicable_specification)
                         for item in parsed.requested_testing_rows]
    confirmed_requirements = [(item.tests_to_be_performed, item.applicable_specifications)
                              for item in requirements]
    return [
        {"label": "Sample information", "word": word_samples, "connlab": connlab_samples},
        {"label": "Tests and specifications", "word": [" · ".join(item) for item in word_requirements],
         "connlab": [" · ".join(item) for item in confirmed_requirements]},
    ]


def selected_fields(review, approval):
    if not approval or review["token"] != approval.get("token"):
        raise ValueError("The Application Form or project values changed. Review the differences again.")
    allowable = {row["key"] for row in review["rows"] if row["selectable"]}
    keys = approval.get("fields") or []
    if len(set(keys)) != len(keys) or not set(keys) <= allowable:
        raise ValueError("Select only available field changes from the current Application Form review.")
    if review["can_create"] and not approval.get("create"):
        raise ValueError("Confirm creation of the Application Form before generation.")
    if review["source"] == "template":
        required = [row["label"] for row in review["rows"]
                    if row["key"] in {"ltr_number", "requested_by", "project_number"} and row["connlab"]
                    and row["state"] != "same" and row["key"] not in keys]
        if required:
            raise ValueError("Select and verify the identity fields needed to create this request: " + ", ".join(required))
    values = {row["key"]: row["connlab"] for row in review["rows"] if row["key"] in keys}
    needed = [row for row in review["rows"] if row["key"] in CONTROLLED
              and row["state"] != "same" and row["key"] not in keys]
    return values, needed
