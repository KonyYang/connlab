"""Recognize ordinary submit forms from the actual package and its registered project number."""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from lxml import etree

from backend.domain.measurement_facts import PROJECT_CODE
from backend.domain.resistance_import_layout import STAGE_MEASURED_CURRENT, STAGE_SPECIFIED_CURRENT
from backend.infrastructure.files.recoverable_output_publisher import require_safe_output_path
from backend.infrastructure.files.report_submission_materials import is_technical
from backend.infrastructure.files.windows_io_path import windows_io_path


_PACKAGE_LIMIT = 32 * 1024 * 1024
_TEXT_LIMIT = 24 * 1024 * 1024
_WORD_TEXT = re.compile(r"word/(?:document|header[^/]*|footer[^/]*)\.xml")
_EXCEL_TEXT = re.compile(r"xl/(?:sharedStrings|worksheets/sheet\d+)\.xml")
_UNFINISHED = re.compile(r"(?:^|[\W_])(?:draft|working[\s_-]*copy|backup|recovery)(?:[\W_]|$)|备份|副本|草稿|临时", re.I)
_LTR = re.compile(r"(?<![a-z0-9-])" + PROJECT_CODE.pattern + r"(?!-)", PROJECT_CODE.flags)

_ROLE_TEXT = {
    "Test Record": ("test record", "fdqf-e-036", "测试记录"),
    "Fee Form": ("fee form", "fee evaluation", "fdqf-e-176", "测试费用"),
    "LLCR Test Record": ("llcr test record", "llcr record"),
    "CR Test Record": ("cr test record", "cr record"),
    "IR/DWV Test Record": ("ir&dwv", "ir/dwv", "fdqf-e-033"),
}


def _allowed_roles(relative: Path) -> tuple[str, ...]:
    parent = relative.parent.as_posix().casefold()
    suffix = relative.suffix.casefold()
    if suffix == ".docx" and parent in {".", "submitted material"}:
        return ("Test Record",)
    if suffix == ".xlsx" and parent in {".", "submitted material"}:
        return ("Fee Form",)
    if suffix == ".xlsx" and parent == "test results":
        return ("LLCR Test Record", "CR Test Record", "IR/DWV Test Record")
    return ()


def read_material(
    path: Path, relative: Path, expected_sha256: str, project_number: str,
) -> tuple[str | None, bool, bool]:
    """Return the vetted role, whether it looks like a form, and whether it is readable without an LTR."""
    roles = _allowed_roles(relative)
    if not roles or is_technical(relative) or _UNFINISHED.search(relative.stem):
        return None, False, False
    name = relative.stem.casefold()
    named = bool(_find_role(name, roles, filename=True))
    require_safe_output_path(path)
    with windows_io_path(path).open("rb") as stream:
        package_bytes = stream.read(_PACKAGE_LIMIT + 1)
    if len(package_bytes) > _PACKAGE_LIMIT:
        return None, named, False
    if sha256(package_bytes).hexdigest() != expected_sha256:
        raise ValueError("A Public Open material changed while being reviewed. Preview again.")
    try:
        text = _package_text(package_bytes, word=relative.suffix.casefold() == ".docx")
    except (BadZipFile, KeyError, ValueError, etree.XMLSyntaxError):
        return None, named, False
    role = _find_role(text, roles)
    number = project_number.casefold()
    embedded_numbers = set(_LTR.findall(text))
    matches = bool(number and re.search(rf"(?<![a-z0-9-]){re.escape(number)}(?![a-z0-9-])", text))
    vetted_role = role if matches and not (embedded_numbers - {number}) else None
    return vetted_role, named or bool(role), not (embedded_numbers or matches)


def _find_role(text: str, roles: tuple[str, ...], *, filename: bool = False) -> str | None:
    for role in roles:
        markers = _ROLE_TEXT[role]
        if any(re.search(rf"(?<!\w){re.escape(marker)}(?!\w)", text) if marker.isascii()
               else marker in text for marker in markers):
            return role
    if not filename and "LLCR Test Record" in roles and all(
        anchor in text for anchor in ("bulk1", "bulk2", "bulk3", "tested by", "test equipment id")
    ):
        # The production LLCR/CR workbook can use category titles rather than a form title.
        current_fields = (
            ("specified current (a)", "measured current (a)"),
            (STAGE_SPECIFIED_CURRENT.casefold(), STAGE_MEASURED_CURRENT.casefold()),
        )
        has_cr_current = "current(unit:a)" in text or any(
            all(field in text for field in pair) for pair in current_fields
        )
        if has_cr_current and "voltage" in text:
            return "CR Test Record"
        if not has_cr_current and "resistance" in text:
            return "LLCR Test Record"
    return None


def _package_text(package_bytes: bytes, *, word: bool) -> str:
    with ZipFile(BytesIO(package_bytes)) as package:
        package.getinfo("word/document.xml" if word else "xl/workbook.xml")
        names = _WORD_TEXT if word else _EXCEL_TEXT
        parts = [part for part in package.infolist() if names.fullmatch(part.filename)]
        if not parts or sum(part.file_size for part in parts) > _TEXT_LIMIT:
            raise ValueError("The form does not have searchable package text within the inspection limit.")
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        text = []
        for part in parts:
            document = etree.fromstring(package.read(part), parser)
            if word:
                text.extend(_joined_text(paragraph) for paragraph in document.iter("{*}p"))
            else:
                for tag in ("{*}si", "{*}is"):
                    text.extend(_joined_text(value) for value in document.iter(tag))
                text.extend(node.text or "" for node in document.iter("{*}oddFooter", "{*}oddHeader"))
    return " ".join(" ".join(text).casefold().split())


def _joined_text(node) -> str:
    return "".join(item.text or "" for item in node.iter("{*}t"))
