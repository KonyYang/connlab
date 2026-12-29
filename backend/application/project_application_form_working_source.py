"""Resolve and fence the Word request used by an explicit backfill operation."""

from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path

from backend.application.project_application_form_target_selection import selected_application_assets
from backend.application.project_request_material_collection_helpers import safe_material_filename
from backend.infrastructure.files.recoverable_output_publisher import file_identity
from backend.infrastructure.office.application_original import parse_original
from backend.infrastructure.office.outlook_msg_gateway import OutlookMsgGateway, OutlookMsgImportError
from backend.modules.intake.application_form_parser import ConflictingRequestNumbers


@dataclass(frozen=True)
class WorkingRequest:
    path: Path
    kind: str
    digest: str
    identity: tuple[int, int]
    email_digest: str | None = None
    attachment_name: str | None = None

    def read(self, path_guard) -> bytes:
        path_guard(self.path)
        if tuple(file_identity(self.path)) != self.identity:
            raise ValueError("The reviewed Application Form was replaced. Review the request again.")
        data = self.path.read_bytes()
        if (sha256(data).hexdigest() != (self.email_digest or self.digest)
                or tuple(file_identity(self.path)) != self.identity):
            raise ValueError("The reviewed Application Form changed. Review the request again.")
        if self.email_digest and self.attachment_name:
            try:
                data = OutlookMsgGateway().read_registered_attachment(self.path, self.attachment_name, self.digest)
            except (OSError, OutlookMsgImportError) as exc:
                raise ValueError("The original message cannot recover the registered request attachment.") from exc
            if (tuple(file_identity(self.path)) != self.identity
                    or sha256(self.path.read_bytes()).hexdigest() != self.email_digest):
                raise ValueError("The original message changed during recovery. Review the request again.")
        return data


class RequestSelectionRequired(ValueError):
    def __init__(self, candidates: list[str]):
        super().__init__("Confirm which Application Form belongs to this project and select the current request.")
        self.candidates = candidates


class RequestSourceMissing(ValueError):
    """A template rebuild is possible after explicit user choice."""


def _normalize(value) -> str:
    return " ".join(str(value or "").casefold().split())


def _snapshot(path: Path, kind: str, path_guard):
    path_guard(path)
    try:
        identity = tuple(file_identity(path))
        data = path.read_bytes()
        if tuple(file_identity(path)) != identity:
            raise ValueError("The file changed while being read.")
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot read {path.name}. Close the document in Word and check file access.") from exc
    digest = sha256(data).hexdigest()
    return WorkingRequest(path, kind, digest, identity), data


def _check_number(parsed, form, ltr):
    number = _normalize(parsed.lab_test_request_number)
    if number and number != _normalize(ltr):
        raise ValueError("The LTR in the Application Form belongs to a different project.")
    reference = _normalize(parsed.project_number)
    expected = _normalize(form.project_number)
    if reference and expected and reference != expected:
        raise ValueError("The project number in the Application Form conflicts with the registered request.")


def _looks_related(parsed, form, project):
    if _normalize(parsed.project_number) and _normalize(parsed.project_number) == _normalize(form.project_number):
        return True
    if not _normalize(parsed.requested_by) or _normalize(parsed.requested_by) != _normalize(form.requester):
        return False
    product_names = {_normalize(item.product_name) for item in parsed.samples if item.product_name}
    return bool(_normalize(project.product_name) and _normalize(project.product_name) in product_names)


def _candidate_name(path, ltr):
    name = path.name.casefold()
    return (path.suffix.casefold() == ".docx" and not name.startswith(("~$", ".connlab-"))
            and ".bak-" not in name and not name.endswith((".bak.docx", ".backup.docx"))
            and name != f"{ltr} Test Record.docx".casefold())


def _recover_mail_attachment(asset, assets, path_guard):
    if not asset.source_package_id or not asset.sha256 or not asset.original_name:
        return None
    mail = [item for item in assets if item.project_id == asset.project_id
            and item.source_package_id == asset.source_package_id and item.path.suffix.casefold() == ".msg"
            and (item.source_role or "").casefold() == "email_source"]
    if len(mail) > 1:
        raise ValueError("Several messages are registered for this request. Review the intake binding before recovery.")
    if not mail:
        return None
    message = mail[0]
    try:
        message.path.stat()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ValueError("Cannot access the registered original message. Check permissions before recovery.") from exc
    source, _ = _snapshot(message.path, "recovery", path_guard)
    if message.sha256 and source.digest != message.sha256:
        raise ValueError("The original message changed. Review the registered source before recovery.")
    source = replace(source, email_digest=source.digest, digest=asset.sha256, attachment_name=asset.original_name)
    return source, source.read(path_guard)


def resolve_working_request(*, submitted, workspace, project, form, assets, collection_store,
                            template_path, manual, candidate, rebuild, path_guard):
    """Return the current working file or an identified recovery source."""
    path_guard(submitted)
    ltr = workspace.dl_number
    sources = [asset for asset in selected_application_assets(assets)
               if asset.project_id == workspace.project_id and asset.path.suffix.casefold() == ".docx"]
    selected = [item for item in sources if (item.source_role or "").casefold() == "selected_application_form"]
    sources = selected or sources
    names = {safe_material_filename(asset.original_name or asset.path.name, asset.asset_id).casefold()
             for asset in sources}
    source_digests = {asset.sha256 for asset in sources if asset.sha256}
    collection = collection_store.latest_by_project(workspace.project_id) if collection_store else None
    if collection:
        for item in collection_store.list_items(collection.collection_id):
            if (item.target_area == "submitted_material" and Path(item.target_path).parent == submitted
                    and not getattr(item, "review_required", False)
                    and (item.source_asset_type == "application_form" or item.source_role == "selected_application_form")):
                names.add(Path(item.target_path).name.casefold())
                if getattr(item, "sha256", None):
                    source_digests.add(item.sha256)
    found, unresolved, conflicts = [], [], {}
    if submitted.exists():
        if not submitted.is_dir():
            raise ValueError("Submitted Material is unavailable. Restore it before working on the request.")
        for path in sorted(submitted.iterdir()):
            if not _candidate_name(path, ltr):
                continue
            bound = path.name.casefold() in names
            source, data = _snapshot(path, "current", path_guard)
            try:
                parsed = parse_original(data, source.digest)
            except ConflictingRequestNumbers as exc:
                raise ValueError(f"{path.name} contains conflicting LTR values. Review it in Word.") from exc
            except ValueError as exc:
                raise ValueError(f"{path.name} cannot be read as Word. Review it before recovering an older request.") from exc
            if _normalize(parsed.form_no) != "e-3718":
                if bound:
                    raise ValueError(f"{path.name} is registered as a request but is not a readable E-3718.")
                continue
            try:
                _check_number(parsed, form, ltr)
            except ValueError as exc:
                conflicts[path.name] = str(exc)
                continue
            if any(asset.path == path for asset in assets):
                raise ValueError("The Application Form is a registered source. Keep it and use a separate working copy.")
            related = _looks_related(parsed, form, project)
            if parsed.lab_test_request_number or source.digest in source_digests or (bound and related):
                found.append((source, parsed))
            else:
                unresolved.append((source, parsed))
    if candidate:
        if candidate in conflicts:
            raise ValueError(conflicts[candidate])
        match = [(source, parsed) for source, parsed in found + unresolved if source.path.name == candidate]
        if len(match) != 1:
            raise ValueError("The selected Application Form is no longer in Submitted Material.")
        source, parsed = match[0]
        return source, source.path, parsed
    if len(found) == 1 and not (unresolved or conflicts):
        source, parsed = found[0]
        return source, source.path, parsed
    if found or unresolved:
        raise RequestSelectionRequired([source.path.name for source, _ in found + unresolved])
    if conflicts:
        raise ValueError(next(iter(conflicts.values())))
    if len(sources) > 1:
        raise ValueError("More than one original request is registered. Resolve the intake selection before recovery.")
    if sources:
        asset = sources[0]
        recovered = None
        if asset.path.is_file():
            recovered = _snapshot(asset.path, "recovery", path_guard)
        else:
            # An unavailable attachment must never be confused with one we cannot read.
            try:
                asset.path.stat()
            except FileNotFoundError:
                recovered = _recover_mail_attachment(asset, assets, path_guard)
            except OSError as exc:
                raise ValueError("Cannot access the registered intake document. Check its location and permissions.") from exc
            else:
                raise ValueError("The registered intake source is not a regular Word file.")
        if recovered:
            source, data = recovered
            if asset.sha256 and source.digest != asset.sha256:
                raise ValueError("The registered intake document changed. Review the source before recovery.")
            parsed = parse_original(data, source.digest)
            if _normalize(parsed.form_no) != "e-3718":
                raise ValueError("The registered intake document is not an E-3718 Application Form.")
            _check_number(parsed, form, ltr)
            name = safe_material_filename(asset.original_name or asset.path.name, asset.asset_id)
            target = submitted / name
            if not _candidate_name(target, ltr):
                raise ValueError("The recovered Application Form would use an unsafe output name.")
            return source, target, parsed
    if not (manual or rebuild):
        raise RequestSourceMissing(
            "No working Application Form or original intake document is available. "
            "Review reconstruction from the approved template."
        )
    source, data = _snapshot(template_path(), "template", path_guard)
    parsed = parse_original(data, source.digest)
    if _normalize(parsed.form_no) != "e-3718" or not parsed.form_rev or parsed.lab_test_request_number:
        raise ValueError("Choose the approved blank E-3718 template with a readable revision in Settings.")
    name = safe_material_filename(f"{ltr} Application Form (Created from project data).docx", form.form_id)
    return source, submitted / name, parsed
