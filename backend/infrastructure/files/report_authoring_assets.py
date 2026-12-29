"""Immutable application-owned evidence copies; never accept a client filesystem path."""
from dataclasses import dataclass
from hashlib import file_digest, sha256
from io import BytesIO
import logging
import os
from pathlib import Path
import re
import stat
from zipfile import ZipFile, BadZipFile
from docx import Document
from contextlib import contextmanager
from lxml import etree
from uuid import uuid4
import tempfile
from threading import Lock
from time import monotonic, time
from backend.infrastructure.office.office_protected_document_gateway import ProtectedWordPackageGateway, OfficeProtectedDocumentError
from backend.infrastructure.files.windows_shell_open import open_associated_file
from backend.shared.office_trace import phase, policy, trace_scope


REFERENCE_REVIEW_PREFIX = "reference-review-"
INTERIM_REVIEW_PREFIX = "interim-review-"
_REFERENCE_REVIEW_TTL = 20 * 60
_REFERENCE_REVIEW_BYTES = 100 * 1024 * 1024
_review_sources = {}
_review_lock = Lock()
_open_preview_lock = Lock()
_OPEN_PREVIEW_TTL = 24 * 60 * 60
_OPEN_PREVIEW_MAX = 32
_OPEN_PREVIEW_KEY = re.compile(r'[a-f0-9]{16}-([a-f0-9]{64})')


def _checked_checksum(source):
    if not re.fullmatch('[a-f0-9]{64}', source.sha256):
        raise ValueError('The report source has an invalid content identity.')
    return source.sha256


def _preview_identity(info):
    return (info.st_dev, info.st_ino, info.st_nlink, info.st_size, info.st_mtime_ns, info.st_mode)


@dataclass(frozen=True)
class ReportCandidate:
    report_revision_id: str
    file_name: str
    file_path: Path


class ReportAuthoringAssets:
    def __init__(self, root: Path, *, report_content=None, approved_template=None):
        self.root = root
        self.report_content = report_content
        self.approved_template = approved_template
        self.customer_output = None
        self._working = None
        self._temporary_paths = {}

    def close(self):
        if self._working:
            try:
                self._working.cleanup()
            except OSError:
                logging.getLogger(__name__).warning('Could not clean the temporary report workspace.')
            finally:
                self._working = None
                self._temporary_paths.clear()

    @property
    def supports_content(self):
        return self.report_content is not None and self.approved_template is not None

    def capture_report(self, data, *, allow_legacy_statistics=False):
        from backend.infrastructure.office.report_authoring.template_content import capture_report_content
        with trace_scope(channel=policy('channel', 'report_preview')):
            with phase('report_template_resolution'):
                template = self.approved_template()
            with phase('report_content_extraction'):
                return capture_report_content(template, data, allow_legacy_statistics=allow_legacy_statistics)

    def compose_report(self, stored, *, template_bytes=None):
        from backend.infrastructure.office.report_authoring.template_content import compose_report_content
        with trace_scope(channel=policy('channel', 'report_preview')):
            with phase('report_template_resolution'):
                template = self.approved_template() if template_bytes is None else template_bytes
            with phase('report_content_materialization'):
                return compose_report_content(template, stored['regions'])

    @staticmethod
    def edit_report_block(content, chapter_id, block_id, **change):
        from backend.infrastructure.office.report_authoring.template_content import edit_report_block
        return edit_report_block(content, chapter_id, block_id, **change)

    def stage_report(self, project_id, source, content):
        checksum = _checked_checksum(source)
        key = (project_id, checksum)
        if key in self._temporary_paths:
            return self._temporary_paths[key]
        folder = self._working_folder() / sha256(project_id.encode()).hexdigest()[:20]
        folder.mkdir(exist_ok=True)
        path = folder / (checksum + '.docx')
        with path.open('xb') as stream:
            stream.write(content)
        self._temporary_paths[key] = path
        return path

    def _working_folder(self):
        if self._working is None:
            self._working = tempfile.TemporaryDirectory(prefix='connlab-report-content-')
        return Path(self._working.name)

    def stage_reference_review(self, project_id, source, content):
        """Keep bounded, uncommitted review inputs outside project storage."""
        if len(content) > 50 * 1024 * 1024:
            raise ValueError("Select a historical report of up to 50 MB.")
        self._stage_pending_review(project_id, [(source, content)], REFERENCE_REVIEW_PREFIX)

    def stage_interim_review(self, project_id, documents):
        self._stage_pending_review(project_id, documents, INTERIM_REVIEW_PREFIX)

    def _stage_pending_review(self, project_id, documents, prefix):
        # A pair and its review manifest must be available together. Selecting
        # a new historical reference is independent of the active Interim review.
        items = {source.source_id: (source, data) for source, data in documents}
        size = sum(len(data) for _, data in items.values())
        if len(items) > 8 or size > _REFERENCE_REVIEW_BYTES:
            raise ValueError('The Word review exceeds the temporary review limits.')
        namespace = self.root.resolve(), project_id
        with _review_lock:
            current = monotonic()
            for key, (_, _, deadline) in tuple(_review_sources.items()):
                if deadline <= current or key[:2] == namespace and key[2].startswith(prefix):
                    del _review_sources[key]
            total = sum(len(data) for _, data, _ in _review_sources.values())
            while _review_sources and (len(_review_sources) + len(items) > 8 or total + size > _REFERENCE_REVIEW_BYTES):
                _, data, _ = _review_sources.pop(next(iter(_review_sources)))
                total -= len(data)
            for source_id, (source, data) in items.items():
                _review_sources[(*namespace, source_id)] = source, data, current + _REFERENCE_REVIEW_TTL

    def forget_reference_review(self, project_id, source_id):
        with _review_lock:
            _review_sources.pop((self.root.resolve(), project_id, source_id), None)

    def pending_review(self, project_id, source_id):
        key = (self.root.resolve(), project_id, source_id)
        with _review_lock:
            review = _review_sources.get(key)
            if not review or review[2] <= monotonic():
                _review_sources.pop(key, None)
                if source_id.startswith(INTERIM_REVIEW_PREFIX):
                    raise LookupError('The Interim preview expired. Refresh the delivery checks.')
                raise LookupError('The historical report review expired. Select the report again.')
            source, data, _ = review
        return source, data

    def reference_review_path(self, project_id, source_id):
        source, data = self.pending_review(project_id, source_id)
        return source, self.stage_report(project_id, source, data)

    def prepare_report_candidate(self, source, generate, revalidate):
        """An internal edit candidate exists only until its business content is recorded."""
        before = sha256(source.read_bytes()).hexdigest()
        revision = uuid4().hex
        folder = self._working_folder() / revision
        folder.mkdir()
        target = folder / 'candidate.docx'
        generate(source, target)
        self._check_path(target)
        if not target.is_file() or not target.stat().st_size:
            raise ValueError('The report edit did not produce a readable candidate.')
        revalidate()
        if sha256(source.read_bytes()).hexdigest() != before:
            raise ValueError('The report source changed during the update. Try again.')
        return ReportCandidate(revision, target.name, target)

    def worksheet_publication(self, project_id, revision):
        from .worksheet_publication import WorksheetPublication
        return WorksheetPublication(self.root.parent, project_id, revision)

    def generation_recovery(self, project_id, request_id):
        key = sha256(f'{project_id}:{request_id}'.encode()).hexdigest()
        return self.root.parent / 'report_output_recovery' / key

    def clear_completed_generation_backup(self, project_id, request_id, checksum):
        """Only remove the exact recoverable bytes for a verified completed request."""
        if not re.fullmatch('[a-f0-9]{64}', checksum):
            raise ValueError('Invalid generated report recovery checksum.')
        folder = self.generation_recovery(project_id, request_id)
        path = folder / (checksum + '.docx')
        self._check_path(path)
        try:
            original = path.stat()
        except FileNotFoundError:
            return False
        if (not stat.S_ISREG(original.st_mode) or original.st_nlink != 1
                or sha256(path.read_bytes()).hexdigest() != checksum):
            raise ValueError('The completed report recovery copy changed.')
        self._check_path(path)
        current = path.stat()
        if (not original.st_ino or original.st_nlink != current.st_nlink or not
                (original.st_dev, original.st_ino, original.st_size, original.st_mtime_ns) ==
                (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)):
            raise ValueError('The completed report recovery copy changed.')
        path.unlink()
        try:
            folder.rmdir()
        except OSError:
            # A diagnostic or user-managed file may also be present. Leave it to its owner.
            pass
        return True

    def _retained_path(self, project_id, source):
        return self.root / sha256(project_id.encode()).hexdigest() / (_checked_checksum(source) + Path(source.file_name).suffix.lower())

    def _customer_path(self, project_id, source):
        if self.customer_output and source.role == 'customer_copy':
            return self.customer_output(project_id, source)
        return None

    def _materialized_path(self, project_id, source):
        if not self.supports_content or source.role not in {'working_copy', 'original'}:
            return None
        key = (project_id, source.sha256)
        if source.role == 'working_copy' and key in self._temporary_paths:
            return self._temporary_paths[key]
        saved = self.report_content(project_id, source.sha256,
                                    origin=source.source_id if source.role == 'original' else None)
        if saved is None:
            return None
        return self.stage_report(project_id, source, self.compose_report(saved))

    def path(self, project_id, source):
        if source.source_id.startswith((REFERENCE_REVIEW_PREFIX, INTERIM_REVIEW_PREFIX)):
            return self.reference_review_path(project_id, source.source_id)[1]
        return (self._materialized_path(project_id, source) or self._customer_path(project_id, source)
                or self._retained_path(project_id, source))

    def read(self, project_id, source):
        if source.source_id.startswith((REFERENCE_REVIEW_PREFIX, INTERIM_REVIEW_PREFIX)):
            saved, data = self.pending_review(project_id, source.source_id)
            if saved.sha256 != source.sha256 or saved.size_bytes != source.size_bytes:
                raise ValueError('The selected Word review input changed.')
            return data
        temporary = self._materialized_path(project_id, source)
        if temporary:
            return temporary.read_bytes()
        external = self._customer_path(project_id, source)
        path = external or self._retained_path(project_id, source)
        self._check_path(path)
        try:
            content = path.read_bytes()
        except FileNotFoundError as exc:
            if external:
                raise ValueError('The customer Word output is missing. Generate and review a new copy.') from exc
            raise
        if len(content) != source.size_bytes or sha256(content).hexdigest() != source.sha256:
            if external:
                raise ValueError('The customer Word output changed. Generate and review a new copy.')
            raise ValueError("The retained evidence copy changed. Upload and review a new source.")
        return content

    def retain(self, project_id, source, content):
        path = self._retained_path(project_id, source)
        self._check_path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._check_path(path)
        try:
            with path.open("xb") as stream:
                stream.write(content)
        except FileExistsError:
            previous = path.read_bytes()
            if len(previous) != source.size_bytes or sha256(previous).hexdigest() != source.sha256:
                raise ValueError("The retained evidence copy changed. Upload and review a new source.")
        return path

    def open_preview(self, project_id, artifact, content):
        stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', Path(artifact.file_name).stem)[:72].rstrip(' .')
        name = f'{stem or "Report"} (Preview {artifact.sha256[:12]}).docx'
        preview_key = sha256(f'{project_id}\0{name}'.encode()).hexdigest()[:16]
        previews = self.root.parent / 'tmp' / 'report-open-v1'
        folder = previews / f'{preview_key}-{sha256(content).hexdigest()}'
        path = folder / name
        with _open_preview_lock:
            self._stage_open_preview(previews, path, content)
            try:
                open_associated_file(str(path))
            except OSError as exc:
                raise ValueError('Windows could not open the report. Check Microsoft Word or export a copy.') from exc

    def _stage_open_preview(self, previews, path, content):
        self._check_path(path)
        previews.mkdir(parents=True, exist_ok=True)
        active = path.parent
        cutoff = time() - _OPEN_PREVIEW_TTL
        remaining = sum(1 for folder in previews.iterdir()
                        if _OPEN_PREVIEW_KEY.fullmatch(folder.name)
                        and (folder == active or not self._retire_open_preview(folder, cutoff)))
        if not active.exists() and remaining >= _OPEN_PREVIEW_MAX:
            raise ValueError('Word preview storage is full. Export this report to view it.')
        active.mkdir(exist_ok=True)
        self._check_path(path)
        if not path.exists():
            with tempfile.TemporaryDirectory(dir=previews) as directory:
                draft = Path(directory) / 'report.docx'
                draft.write_bytes(content)
                try:
                    draft.rename(path)
                except FileExistsError:
                    pass  # Another instance may already have staged these bytes.
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.read_bytes() != content:
            raise ValueError('The Word preview changed. Export a copy to view the retained version.')
        # Word keeps using the file after launch. Renew the lease on every open.
        active.touch()
        if info.st_mode & stat.S_IWRITE:
            path.chmod(stat.S_IREAD)

    def _retire_open_preview(self, folder, cutoff):
        match = _OPEN_PREVIEW_KEY.fullmatch(folder.name)
        try:
            self._check_path(folder)
            original = folder.stat()
            if not stat.S_ISDIR(original.st_mode) or original.st_mtime >= cutoff:
                return False
            entries = list(folder.iterdir())
            if len(entries) > 1 or any(item.suffix.lower() != '.docx' or '(Preview ' not in item.name
                                       for item in entries):
                return False  # Word lock files and unknown material stay in place.
            for path in entries:
                self._check_path(path)
                before = path.stat()
                if not stat.S_ISREG(before.st_mode) or not before.st_ino or before.st_nlink != 1:
                    return False
                with path.open('rb') as opened:
                    if (_preview_identity(os.fstat(opened.fileno())) != _preview_identity(before)
                            or file_digest(opened, 'sha256').hexdigest() != match[1]):
                        return False
                self._check_path(path)
                if (_preview_identity(before) != _preview_identity(path.stat())
                        or folder.stat().st_mtime_ns != original.st_mtime_ns):
                    return False
                if not before.st_mode & stat.S_IWRITE:
                    path.chmod(stat.S_IREAD | stat.S_IWRITE)
                try:
                    path.unlink()
                except OSError:
                    # Word may still be holding this verified preview open.
                    if path.exists() and path.stat().st_ino == before.st_ino:
                        path.chmod(before.st_mode)
                    raise
            folder.rmdir()
            return True
        except (OSError, ValueError):
            logging.getLogger(__name__).debug('Deferred cleanup of an expired Word preview.')
            return False

    @staticmethod
    def _check_path(path):
        for item in (path, *path.parents):
            if item.is_symlink() or (item.exists() and getattr(item.stat(), "st_file_attributes", 0) & 0x400):
                raise ValueError("Report storage contains a redirected path. Use local application storage.")


@contextmanager
def readable_word_bytes(content):
    with tempfile.TemporaryDirectory(prefix="connlab-report-evidence-") as directory:
        source = Path(directory) / "source.docx"
        source.write_bytes(content)
        try:
            with ProtectedWordPackageGateway().readable_copy(source) as readable:
                yield readable.read_bytes()
        except OfficeProtectedDocumentError as exc:
            raise ValueError("The protected report cannot be opened with the configured report password.") from exc


def inspect_upload(file_name: str, content: bytes, role: str, project_dl: str) -> str:
    if not file_name or len(file_name) > 255 or any(char in file_name for char in '\\/:\x00') or file_name in {".", ".."}:
        raise ValueError("Choose a file with a plain filename.")
    limit = 220 if role == 'tools_result_package' else 50
    if not content or len(content) > limit * 1024 * 1024:
        if role == 'tools_result_package':
            raise ValueError('Choose a nonempty Tools result package smaller than 220 MB.')
        raise ValueError("Choose a non-empty source smaller than 50 MB.")
    suffix = Path(file_name).suffix.lower()
    if role == 'tools_result_package':
        if suffix not in {'.zip', '.tar'}:
            raise ValueError('Choose a Tools results package or import a temperature results folder.')
        # Its bounded container, source hashes and reviewed decisions are checked
        # by the injected result-package reader before this source is retained.
        return ''
    allowed = {".docx", ".xlsx", ".csv", ".pdf", ".png", ".jpg", ".jpeg", ".txt"}
    if suffix not in allowed:
        raise ValueError("Use DOCX, XLSX, CSV, PDF, PNG, JPEG or text evidence.")
    if role == 'photo' and suffix not in {'.png', '.jpg', '.jpeg'}:
        raise ValueError('Retain a PNG or JPEG file for photo-slot replacement.')
    if role in {'temperature', 'cr', 'mechanical'} and suffix not in {'.xlsx', '.csv'}:
        raise ValueError('Use XLSX or CSV measurement sources. Retain other formats as supporting evidence.')
    if suffix == ".docx":
        with readable_word_bytes(content) as readable:
            return _inspect_office(readable, suffix, role, project_dl)
    if suffix == ".xlsx":
        _inspect_office(content, suffix, role, project_dl)
    if role in {"original", "layout_reference"}:
        raise ValueError("The report original or approved layout must be a DOCX file.")
    return ""


def _section_text(document, kind):
    paragraphs = []
    for section in document.sections:
        for prefix in ('', 'first_page_', 'even_page_'):
            story = getattr(section, prefix + kind)
            if story.is_linked_to_previous:
                continue
            # Join split runs within a paragraph, keeping table cells and nested
            # text boxes separate so adjacent text cannot extend a DL number.
            by_paragraph = {}
            for node in story._element.xpath('.//w:t'):
                paragraph = next(node.iterancestors('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p'), None)
                by_paragraph.setdefault(paragraph, []).append(node.text or '')
            paragraphs.extend(''.join(parts) for parts in by_paragraph.values())
    return '\n'.join(paragraphs)


def _inspect_office(content, suffix, role, project_dl):
    if suffix in {".docx", ".xlsx"}:
        try:
            with ZipFile(BytesIO(content)) as archive:
                if len(archive.infolist()) > 5000 or sum(item.file_size for item in archive.infolist()) > 200 * 1024 * 1024:
                    raise ValueError("The source expands beyond the supported document size.")
                if len(set(archive.namelist())) != len(archive.namelist()):
                    raise ValueError('The source has duplicate package parts; use a valid Office file.')
                for name in archive.namelist():
                    if name.endswith(('.xml', '.rels')):
                        root = etree.fromstring(archive.read(name), parser=etree.XMLParser(resolve_entities=False, no_network=True))
                        if root.getroottree().docinfo.doctype:
                            raise ValueError('Document type declarations are unsupported in report evidence.')
        except (BadZipFile, etree.XMLSyntaxError) as exc:
            raise ValueError("The Office source is unreadable. Choose a valid file.") from exc
    if role not in {"original", "layout_reference"}:
        return ""
    if suffix != ".docx":
        raise ValueError("The report original or approved layout must be a DOCX file.")
    try:
        document = Document(BytesIO(content))
        headers = _section_text(document, 'header')
        footers = _section_text(document, 'footer')
        ids = {value.upper() for value in re.findall(r"\bDL-[A-Za-z0-9-]+", headers, re.I)}
        if len(ids) > 1 or (role == "original" and len(ids) != 1) or not re.search(r"(?<![A-Z0-9])E-3707(?![A-Z0-9])", footers, re.I):
            raise ValueError("Choose an E-3707 Internal Report with one DL identity, or explicitly select a blank approved template as a layout reference.")
        report_dl = next(iter(ids), "")
        if role == "original" and (not project_dl or report_dl != project_dl.upper()):
            raise ValueError("This original belongs to another project. Select it explicitly as a layout reference instead.")
        return report_dl
    except (KeyError, OSError, BadZipFile) as exc:
        raise ValueError("The Internal Report cannot be read.") from exc
