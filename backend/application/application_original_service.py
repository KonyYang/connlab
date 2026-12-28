"""Explicit selection of an Application Form import. No background filesystem discovery."""

from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
import re
from uuid import uuid4

from backend.application.intake_mappers import to_application_form
from backend.application.project_application_form_target_selection import selected_application_assets
from backend.application.project_request_material_collection_helpers import safe_material_filename
from backend.domain import LtrStatus
from backend.infrastructure.office.application_original import parse_original


class ApplicationOriginalService:
    def __init__(self, *, forms, projects, assets, workspaces, ltrs):
        self.forms, self.projects, self.assets = forms, projects, assets
        self.workspaces, self.ltrs = workspaces, ltrs

    def inventory(self, project_id):
        project = self.projects.get(project_id)
        if not project:
            raise LookupError("Project not found.")
        workspace = self.workspaces.get_by_project(project_id)
        numbers = {row.ltr_number.strip().upper() for row in self.ltrs.list_by_project(project_id)
                   if row.is_current_owner and row.status == LtrStatus.REGISTERED}
        if workspace:
            if workspace.project_id != project_id:
                raise ValueError("The selected project folder belongs to a different project.")
            numbers.add(workspace.dl_number.strip().upper())
        if len(numbers) > 1:
            raise ValueError("Check the current LTR and linked project folder before importing.")
        forms = [{"form_id": form.form_id, "form_no": form.form_no, "revision": form.revision,
                  "requester": form.requester, "project_number": form.project_number}
                 for form in self.forms.list_by_project(project_id)]
        return {"project_id": project_id, "ltr": next(iter(numbers), ""), "product": project.product_name,
                "forms": forms, "versions": self.forms.original_history(project_id)}

    def download(self, project_id, revision):
        original = self.forms.current_original(project_id, revision)
        if not original or original.project_id != project_id:
            raise LookupError("The imported version is unavailable.")
        if sha256(original.data).hexdigest() != original.sha256:
            raise ValueError("The imported version is damaged. Restore a verified copy.")
        return original

    def import_original(self, project_id, *, filename, data, form_id=None, review_token=None):
        """A review is read-only. Commit rechecks the same input, binding and retained revision."""
        if Path(filename).suffix.lower() != ".docx" or Path(filename).name != filename:
            raise ValueError("Choose an E-3718 DOCX file.")
        inventory = self.inventory(project_id)
        forms, versions = inventory["forms"], inventory["versions"]
        active = versions[0] if versions else None
        if forms and not form_id and len(forms) == 1:
            form_id = forms[0]["form_id"]
        form = self.forms.get(form_id) if form_id else None
        if (forms or form_id) and (not form or form.project_id != project_id):
            raise ValueError("Select the request registered for this project.")
        if active and active["form_id"] != form_id:
            raise ValueError("This selection does not match the previously imported request.")
        digest = sha256(data).hexdigest()
        parsed = parse_original(data, digest)
        if (parsed.form_no or "").strip().upper() != "E-3718":
            raise ValueError("Could not identify an E-3718 Application Form. Check the form number.")
        number = (parsed.lab_test_request_number or "").strip().upper()
        if inventory["ltr"] and number and number != inventory["ltr"]:
            raise ValueError("The LTR in the selected document does not match this project.")
        source_asset, output = self._destination(project_id, form_id, active, filename, inventory["ltr"])
        current = active["revision"] if active else 0
        review = {
            "project_id": project_id, "revision": current, "form_id": form_id, "source_name": filename,
            "output_name": output, "sha256": digest, "registered_ltr": inventory["ltr"], "document_ltr": number,
            "requester": parsed.requested_by, "project_number": parsed.project_number, "sample_count": len(parsed.samples),
            "form_no": parsed.form_no, "form_revision": parsed.form_rev,
            "unchanged": bool(active and active["sha256"] == digest),
        }
        payload = {"review": review, "asset": source_asset, "form": asdict(form) if form else None}
        token = sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
        if review_token is None:
            return {**review, "review_token": token}
        if review_token != token:
            raise ValueError("The request or project changed. Preview the Application Form again.")
        if not form:
            form = self.forms.create(to_application_form(uuid4().hex, project_id, parsed))
        # An import changes the source document. It never silently overwrites reviewed
        # project facts, confirmed Basic Information, samples or the registered LTR.
        saved = self.forms.retain_original(form, data=data, source_name=filename, output_name=output,
            source_asset_id=source_asset, expected_revision=current,
            values={"import": asdict(parsed), "project_at_import": asdict(form)})
        return {"project_id": project_id, "revision": saved.revision, "sha256": saved.sha256}

    def _destination(self, project_id, form_id, active, filename, ltr):
        original = self.forms.current_original(project_id) if active else None
        if original:
            return original.source_asset_id, original.output_name
        assets = selected_application_assets(self.assets.list_by_project(project_id))
        candidates = [a for a in assets if a.path.suffix.casefold() == ".docx"]
        matching = [a for a in candidates if a.asset_id == form_id]
        if not matching:
            matching = [a for a in candidates if (a.original_name or a.path.name).casefold() == filename.casefold()]
        if not matching and len(candidates) == 1:
            matching = candidates
        if candidates and len(matching) != 1:
            raise ValueError("Several request files are registered. Select the matching original by name.")
        asset = matching[0] if matching else None
        name = (asset.original_name or asset.path.name) if asset else filename
        output = safe_material_filename(name, form_id or project_id)
        if (output.startswith("~$") or output.casefold() == f"{ltr} Test Record.docx".casefold()
                or re.search(r"(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])\.", output)):
            raise ValueError("Choose a request with a safe, distinct output name.")
        return asset.asset_id if asset else None, output
