"""Disposable probes using the production Word gateway and verification paths."""
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import os
import stat
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from time import monotonic, sleep
from xml.etree import ElementTree
from zipfile import ZipFile

from docx import Document

from backend.shared.office_trace import event, phase, policy, snapshot
from .application_form_saved_package import saved_control_lab_values
from .application_form_word_session import ApplicationFormWordSession
from .office_facade import OfficeFacade
from .report_authoring.visual_preview import WordReportPreview


def comparison_root():
    """Use only the ordinary user's existing local Temp with their explicit opt-in."""
    if os.name != "nt" or not os.environ.get("LOCALAPPDATA"):
        return None
    folder = Path(os.environ["LOCALAPPDATA"]) / "Temp"
    try:
        return _checked_root(folder)
    except OSError:
        return None


def _checked_root(folder):
    if (not folder.is_absolute() or folder.drive.startswith("\\\\") or not folder.is_dir()
            or folder.resolve() == Path(gettempdir()).resolve()
            or any(p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT for p in (folder, *folder.parents))):
        return None
    return folder


@contextmanager
def _copy(data):
    with phase("working_copy"):
        tmp = TemporaryDirectory(prefix="connlab-office-", dir=policy("work_root"))
    failed = False
    try:
        path = Path(tmp.name) / "form.docx"
        with phase("write_docx"):
            path.write_bytes(data)
            event("source", sha256=sha256(data).hexdigest(), artifact=snapshot(path))
        yield path
        with phase("replace_readback"):
            # Only a verified, disposable probe output is eligible for this check.
            digest = sha256(path.read_bytes()).digest()
            swap = path.with_suffix(".probe")
            swap.write_bytes(path.read_bytes())
            os.replace(swap, path)
            if sha256(path.read_bytes()).digest() != digest:
                raise ValueError("Private copy replacement mismatch")
            event("replaced_copy", artifact=snapshot(path))
    except BaseException:
        failed = True
        raise
    finally:
        try:
            with phase("cleanup"):
                tmp.cleanup()
        except Exception:
            if not failed:
                raise


def _check_sample(data):
    # Uploads are opt-in data, never code, embedded packages or linked templates.
    with ZipFile(BytesIO(data)) as package:
        if sum(item.file_size for item in package.infolist()) > 80 * 1024 * 1024:
            raise ValueError("Oversized sample")
        if b"macroenabled" in package.read("[Content_Types].xml").lower():
            raise ValueError("Use a macro-free sample")
        for entry in package.namelist():
            if any(s in entry.lower() for s in ("vbaproject", "activex/", "embeddings/")):
                raise ValueError("Embedded content")
            if entry.endswith(".rels"):
                for rel in ElementTree.fromstring(package.read(entry)):
                    if (rel.get("TargetMode", "").lower() == "external"
                            and not rel.get("Type", "").endswith("/hyperlink")):
                        raise ValueError("External attachment")
        if not ElementTree.fromstring(package.read("word/document.xml")).findall(
                ".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}sdt"):
            raise ValueError("Select a form with Word controls")


class WordProbes:
    @staticmethod
    def confirm_exit(pids):
        # Quit can return before WINWORD disappears. Only observe, never signal a PID.
        try:
            from win32process import EnumProcesses
            deadline = monotonic() + 2
            while set(pids).intersection(EnumProcesses()):
                if monotonic() >= deadline:
                    return False
                sleep(0.05)
            return True
        except Exception as exc:
            event("process_check", status="unavailable", error=type(exc).__name__)
            return None

    @staticmethod
    def sample():
        data = BytesIO()
        Document().save(data)
        return data.getvalue()

    @staticmethod
    def blank(data):
        if not WordReportPreview.available():
            return "word_still_busy"
        value = "ConnLab Word persistence check"
        with _copy(data) as path:
            with ApplicationFormWordSession() as session:
                session.watch_file(path)
                document = session.open_document(path)
                with phase("field_write"):
                    document.Content.Text = value
                    if document.Content.Text.strip() != value:
                        raise ValueError("Memory mismatch")
                event("before_save", artifact=snapshot(path))
                with phase("save", call="Document.Save"):
                    document.Save()
                event("after_save", artifact=snapshot(path))
                session.close_document(document)
                event("after_close", artifact=snapshot(path))
            with phase("disk_verify"):
                if Document(path).paragraphs[0].text != value:
                    raise ValueError("Disk mismatch")
            with phase("reopen"), ApplicationFormWordSession() as session:
                document = session.open_document(path, read_only=True)
                if document.Content.Text.strip() != value:
                    raise ValueError("Reopen mismatch")

    @staticmethod
    def form(data, *, date_only, header):
        if not WordReportPreview.available():
            return "word_still_busy"
        fields = {"received_date": "12/18/2026"}
        if not date_only:
            fields.update(lab="ConnLab QA", assigned_personnel="Office Probe",
                          estimated_completion_date="12/28/2026", sample_condition="Good")
        with phase("validate_sample"):
            _check_sample(data)
            before = saved_control_lab_values(BytesIO(data), set(fields))
            if not set(fields) <= before.keys():
                raise ValueError("Incomplete Section 2 sample")
        with _copy(data) as path:
            office = OfficeFacade()
            values = dict(fields, ltr_number="DL-2099-12-999") if header else fields
            with phase("write_form"):
                receipt = office.write_word_application_form_fields_with_owned_session(
                    path, values, sample_rows=())
                if receipt.issues:
                    raise ValueError("Unverified targets")
            with phase("independent_readback"):
                checked = office.verify_saved_lab_fields(path, fields)
                if checked.issues:
                    raise ValueError("Reopen mismatch")
                event("verified_fields", changed=[c.field_key for c in receipt.changed_fields],
                      unchanged=[c.field_key for c in receipt.unchanged_fields],
                      artifact=snapshot(path), status="passed")
                if not any(c.field_key in fields for c in receipt.changed_fields):
                    return "already_equal"

    @staticmethod
    def pdf(data):
        return WordReportPreview().render(data, review={}, cancel=policy("cancel"))["page_count"]
