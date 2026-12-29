"""Explicit rescue and metadata migration from records left by older ConnLab versions."""

from dataclasses import replace
from hashlib import sha256

from backend.infrastructure.office.report_authoring.application_conditions import legacy_transfer_time_hint
from backend.shared.office_trace import event


class LegacyApplicationFormSource:
    """Recover verified evidence without making it an input to normal operations."""

    def __init__(self, *, forms, projects):
        self._forms = forms
        self._projects = projects

    def download(self, project_id):
        if self._projects.get(project_id) is None:
            raise LookupError("Project not found.")
        original = self._forms.current_original(project_id)
        if original is None:
            raise LookupError("No legacy Application Form copy is available for this project.")
        form = self._forms.get(original.form_id)
        if original.project_id != project_id or form is None or form.project_id != project_id:
            event("application_form.legacy_recovery", status="failed", reason="source_binding")
            raise ValueError("The legacy Application Form does not match this project.")
        if not original.data or sha256(original.data).hexdigest() != original.sha256:
            event("application_form.legacy_recovery", status="failed", reason="source_digest")
            raise ValueError("The legacy Application Form copy is damaged. Check another copy of the original evidence.")
        event("application_form.legacy_recovery", status="passed", size_bytes=len(original.data))
        return original

    def review_hint(self, project_id, *, expected_review=None):
        """Preview or adopt only an unambiguous informational hint from an old copy."""
        original = self.download(project_id)
        forms = self._forms.list_by_project(project_id)
        if len(forms) != 1 or forms[0].form_id != original.form_id:
            if expected_review is None:
                return {"source_name": original.source_name, "transfer_time_hint": None, "review_token": None}
            raise ValueError("The legacy request cannot be matched to one current application record.")
        form = forms[0]
        hint = legacy_transfer_time_hint(original)
        token = sha256(
            repr((project_id, original.revision, original.sha256, form.form_id, hint)).encode("utf-8")
        ).hexdigest()
        if expected_review is None:
            return {"source_name": original.source_name, "transfer_time_hint": hint or None, "review_token": token}
        if expected_review != token:
            raise ValueError("The legacy Application Form changed. Review the timing hint again.")
        if not hint:
            raise ValueError("The legacy Application Form has no unambiguous transfer-time statement to retain.")
        if form.transfer_time_hint and form.transfer_time_hint != hint:
            raise ValueError("The current application already has a different transfer-time hint. Its value was preserved.")
        if not form.transfer_time_hint:
            self._forms.update(replace(form, transfer_time_hint=hint))
        event("application_form.legacy_hint_migration", status="passed")
        return {"transfer_time_hint": hint}
