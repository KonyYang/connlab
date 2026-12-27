"""Read an uploaded or retained Word package in a short-lived, isolated location."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.modules.intake import ApplicationFormParser
from backend.modules.intake.application_form_parser import ConflictingRequestNumbers


def parse_original(data: bytes, digest: str):
    if not data or sha256(data).hexdigest() != digest:
        raise ValueError("The Application Form original is damaged. Restore a verified version or re-import it.")
    with TemporaryDirectory(prefix="connlab-request-") as folder:
        copy = Path(folder) / "request.docx"
        copy.write_bytes(data)
        try:
            return ApplicationFormParser().parse(copy)
        except ConflictingRequestNumbers:
            raise
        except Exception as exc:
            raise ValueError("Could not read the Application Form. Choose a readable E-3718 DOCX file.") from exc
