"""Application Form Word field mapping constants."""

OPTIONAL_WORD_FIELD_WARNING_PREFIX = "Application Form kept the original value in "

# The legacy Section 2 API and the project Workbench use different keys for this field.
PERSONNEL_LABELS = ("lab personnel assigned", "assigned personnel", "assigned engineer", "test engineer", "tested by")

APPLICATION_FORM_FIELD_LABELS: dict[str, tuple[str, ...]] = {
    "ltr_number": ("ltr number", "lab test request number", "dl number"),
    "project_number": ("project number", "project no", "project #"),
    "project_type": ("project type",),
    "test_type": ("test type",),
    "product_description": ("product description", "product name"),
    "description_pn": ("description p/n", "description and part number"),
    "test_item": ("requested testing", "description of requested testing", "tests to be performed", "test request"),
    "applicable_specifications": ("applicable specifications", "applicable specification"),
    "request_date": ("request date", "requested date", "date of request"),
    "results_format": ("results format",),
    "post_testing_disposition": ("post-testing sample disposition", "post-testing disposition", "post test ing sample disposition"),
    "additional_information": ("additional information",),
    "test_fee": ("test fee", "testing fee"),
    "test_result": ("test result", "test results"),
    "sample_deposition": ("sample deposition",),
    "failed_item": ("failed item", "failed items"),
    "remarks_po": ("remarks / po", "remarks po"),
    "test_sample_status": ("test sample status", "sample status"),
    "requester": ("requester", "requestor", "requested by", "requested by requestor"),
    "requested_by": ("requester", "requestor", "requested by", "requested by requestor"),
    "phone": ("phone", "phone number", "phone #", "telephone", "tel"),
    "email": ("email", "e mail", "e-mail of requestor"),
    "business_unit": ("business unit", "bu"),
    "location": ("mfg site", "manufacturing site", "site"),
    "manufacturing_site": ("mfg site", "manufacturing site", "site"),
    "requested_completion_date": (
        "requested completion date",
        "request completion date",
        "requested testing completion date",
    ),
    "confidential": ("confidential tests or samples", "confidential test or samples", "confidential"),
    "sub_contract": ("can testing be subcontracted", "subcontracted", "sub-contract", "subcontract", "subcontract permission"),
    "send_report_copies_to": (
        "send copies of test results reports to",
        "send copies of test results/reports to",
        "send copies",
    ),
    "lab": ("lab", "laboratory", "lab performing the tests"),
    "project_leader": PERSONNEL_LABELS,
    "assigned_personnel": PERSONNEL_LABELS,
    "received_date": (
        "date lab received samples",
        "received date",
        "sample received date",
    ),
    "estimated_completion_date": (
        "estimated completion date",
        "estimated complete date",
    ),
    "sample_condition": (
        "condition of samples when received",
        "sample condition",
        "sample received condition",
    ),
}

APPLICATION_FORM_NEXT_ROW_FIELDS = {
    "project_type",
    "test_type",
    "test_sample_status",
}

APPLICATION_FORM_LAB_FIELDS = frozenset({
    "lab", "project_leader", "assigned_personnel", "received_date",
    "estimated_completion_date", "sample_condition",
})

APPLICATION_FORM_CRITICAL_FIELDS = {
    "ltr_number",
    "lab",
    "project_leader",
    "assigned_personnel",
    "received_date",
    "estimated_completion_date",
    "sample_condition",
}
