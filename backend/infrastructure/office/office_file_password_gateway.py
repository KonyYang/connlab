"""Password-protect Office files through file-level or owned COM automation."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
import struct
from typing import Callable
from urllib.parse import unquote
from xml.etree import ElementTree
import zipfile

from backend.infrastructure.office.office_lifecycle import OfficeAutomationUnavailable


class OfficeFilePasswordError(RuntimeError):
    """Raised when Office cannot create or verify a protected output."""


class OfficeFilePasswordGateway:
    """Create password-protected Office copies without retaining COM ownership."""

    def __init__(
        self,
        *,
        dispatch: Callable[[str], object] | None = None,
        com_runtime: object | None = None,
        output_verifier: Callable[[Path, str], None] | None = None,
    ) -> None:
        self._dispatch = dispatch
        self._com_runtime = com_runtime
        self._output_verifier = output_verifier or _verify_password_protected_output

    @staticmethod
    def is_encrypted(path: Path) -> bool:
        """Inspect existing Office protection without opening an Office application."""
        import msoffcrypto

        try:
            if not _office_encryption_marker(path):
                return False
            with path.open("rb") as source:
                return msoffcrypto.OfficeFile(source).is_encrypted()
        except Exception as exc:
            raise ValueError("Cannot read the Office encryption metadata.") from exc

    @staticmethod
    def verify_workbench_output(path: Path, password: str) -> None:
        """Decrypt the stage and check its Office content before publishing or archiving."""
        import msoffcrypto
        import olefile

        suffix = path.suffix.lower()
        try:
            with path.open("rb") as source, BytesIO() as plain:
                package = msoffcrypto.OfficeFile(source)
                if not package.is_encrypted():
                    raise ValueError("Unprotected file")
                if suffix in {".docx", ".xlsx", ".pptx"}:
                    package.load_key(password=password, verify_password=True)
                    package.decrypt(plain, verify_integrity=True)
                    _verify_ooxml_content(plain, suffix)
                else:
                    package.load_key(password=password)
                    package.decrypt(plain)
                    plain.seek(0)
                    with olefile.OleFileIO(plain) as compound:
                        streams = ("WordDocument",) if suffix == ".doc" else ("Workbook", "Book")
                        if not any(compound.exists(name) and compound.get_size(name) for name in streams):
                            raise ValueError("Missing Office document stream")
        except Exception:
            raise OfficeFilePasswordError(
                "The protected output could not be read with the project password."
            ) from None

    def encrypt_and_verify(
        self,
        *,
        source_path: Path,
        output_path: Path,
        password: str,
        office_kind: str,
    ) -> None:
        """Write a protected output, then verify its encryption markers.

        ``password`` is deliberately applied to both Office open/read and
        edit/write protection wherever the file format exposes both fields.
        This keeps standalone Tools copies aligned with Project Workbench
        encryption; PowerPoint exposes one file password, which governs both
        opening and subsequent editing.
        """
        source = Path(source_path)
        output = Path(output_path)
        if not source.is_file():
            raise FileNotFoundError(f"Office source file does not exist: {source.name}")
        if not password:
            raise ValueError("An Office open and edit password is required.")
        expected_kind = _kind_from_suffix(source.suffix.lower())
        if expected_kind != office_kind:
            raise ValueError(f"Unsupported or mismatched Office file type: {source.suffix}")
        if office_kind == "word" and source.suffix.lower() == ".docx":
            try:
                _encrypt_ooxml_package(source, output, password)
                self._output_verifier(output, "word")
            except Exception as exc:
                output.unlink(missing_ok=True)
                if isinstance(exc, (FileNotFoundError, ValueError, OfficeFilePasswordError)):
                    raise
                raise OfficeFilePasswordError(_safe_office_error(exc)) from None
            return
        dispatch, com_runtime = self._automation()
        com_runtime.CoInitialize()
        try:
            if office_kind == "word":
                self._encrypt_word(dispatch, source, output, password)
            elif office_kind == "excel":
                self._encrypt_excel(dispatch, source, output, password)
            elif office_kind == "powerpoint":
                self._encrypt_powerpoint(dispatch, source, output, password)
            else:  # pragma: no cover - guarded by expected_kind
                raise ValueError(f"Unsupported Office kind: {office_kind}")
        except Exception as exc:
            if output.exists():
                output.unlink()
            if isinstance(exc, (FileNotFoundError, ValueError, OfficeFilePasswordError)):
                raise
            raise OfficeFilePasswordError(_safe_office_error(exc)) from None
        finally:
            com_runtime.CoUninitialize()

    def _automation(self) -> tuple[Callable[[str], object], object]:
        if self._dispatch is not None and self._com_runtime is not None:
            return self._dispatch, self._com_runtime
        try:
            import pythoncom  # type: ignore[import-not-found]
            import win32com.client  # type: ignore[import-not-found]
        except ImportError as exc:  # pragma: no cover - depends on Windows release host
            raise OfficeAutomationUnavailable(
                "Office file encryption requires pywin32 and desktop Microsoft Office."
            ) from exc
        return win32com.client.DispatchEx, pythoncom

    def _encrypt_word(
        self,
        dispatch: Callable[[str], object],
        source: Path,
        output: Path,
        password: str,
    ) -> None:
        app = dispatch("Word.Application")
        document = None
        verification = None
        try:
            app.Visible = False
            app.DisplayAlerts = 0
            document = app.Documents.Open(
                FileName=str(source),
                PasswordDocument=password,
                WritePasswordDocument=password,
                ReadOnly=False,
                AddToRecentFiles=False,
                Visible=False,
            )
            file_format = document.SaveFormat
            document.Password = password
            document.WritePassword = password
            document.SaveAs2(
                FileName=str(output),
                FileFormat=file_format,
                AddToRecentFiles=False,
                ReadOnlyRecommended=False,
            )
            document.Close(SaveChanges=False)
            document = None
            self._output_verifier(output, "word")
        finally:
            _close_owned_office_resources(
                app,
                (
                    (verification, lambda value: value.Close(SaveChanges=False)),
                    (document, lambda value: value.Close(SaveChanges=False)),
                ),
            )

    def _encrypt_excel(
        self,
        dispatch: Callable[[str], object],
        source: Path,
        output: Path,
        password: str,
    ) -> None:
        app = dispatch("Excel.Application")
        workbook = None
        verification = None
        try:
            app.Visible = False
            app.DisplayAlerts = False
            app.EnableEvents = False
            workbook = app.Workbooks.Open(
                Filename=str(source),
                UpdateLinks=0,
                ReadOnly=False,
                Password=password,
                IgnoreReadOnlyRecommended=True,
                AddToMru=False,
            )
            file_format = workbook.FileFormat
            workbook.SaveAs(
                Filename=str(output),
                FileFormat=file_format,
                Password=password,
                WriteResPassword=password,
                ReadOnlyRecommended=False,
                CreateBackup=False,
                AddToMru=False,
            )
            workbook.Close(SaveChanges=False)
            workbook = None
            self._output_verifier(output, "excel")
        finally:
            _close_owned_office_resources(
                app,
                (
                    (verification, lambda value: value.Close(SaveChanges=False)),
                    (workbook, lambda value: value.Close(SaveChanges=False)),
                ),
            )

    def _encrypt_powerpoint(
        self,
        dispatch: Callable[[str], object],
        source: Path,
        output: Path,
        password: str,
    ) -> None:
        app = dispatch("PowerPoint.Application")
        presentation = None
        try:
            presentation = app.Presentations.Open(
                FileName=f"{source.resolve()}::{password}",
                ReadOnly=False,
                Untitled=False,
                WithWindow=False,
            )
            presentation.Password = password
            # Preserve the actual format, independent of the operator's SaveAs default.
            presentation.SaveAs(str(output), 1 if source.suffix.lower() == ".ppt" else 24)
            presentation.Close()
            presentation = None
            self._output_verifier(output, "powerpoint")
        finally:
            _close_owned_office_resources(
                app,
                ((presentation, lambda value: value.Close()),),
            )


def _kind_from_suffix(suffix: str) -> str | None:
    if suffix in {".doc", ".docx"}:
        return "word"
    if suffix in {".xls", ".xlsx"}:
        return "excel"
    if suffix in {".ppt", ".pptx"}:
        return "powerpoint"
    return None


def _verify_ooxml_content(plain: BytesIO, suffix: str) -> None:
    """Check the main Office part selected by the package relationship and the remaining ZIP entries."""
    expected_root = {".docx": "document", ".xlsx": "workbook", ".pptx": "presentation"}[suffix]
    with zipfile.ZipFile(plain) as archive:
        relationships = ElementTree.fromstring(archive.read("_rels/.rels"))
        main_parts = [
            unquote(link.attrib["Target"]).lstrip("/")
            for link in relationships
            if link.get("Type", "").endswith("/officeDocument") and link.get("TargetMode") != "External"
        ]
        if len(main_parts) != 1:
            raise ValueError("Missing main Office document relationship")
        with archive.open(main_parts[0]) as main:
            root = ElementTree.parse(main).getroot()
        if root.tag.rsplit("}", 1)[-1] != expected_root or archive.testzip() is not None:
            raise ValueError("Invalid Office document content")


def _encrypt_ooxml_package(
    source: Path,
    output: Path,
    password: str,
) -> None:
    """Encrypt one OOXML package without starting an interactive Office process."""
    import msoffcrypto

    with source.open("rb") as source_stream:
        package = msoffcrypto.OfficeFile(source_stream)
        with output.open("wb") as output_stream:
            package.encrypt(password, output_stream)


def _verify_password_protected_output(path: Path, office_kind: str) -> None:
    """Verify Office's documented encryption marker without reopening a password dialog."""
    marker = _office_encryption_marker(path)
    if marker is None:
        raise OfficeFilePasswordError("Office output is not a password-protected container.")
    if not marker:
        raise OfficeFilePasswordError(
            f"{office_kind.title()} output does not contain Office password-encryption data."
        )


def _office_encryption_marker(path: Path) -> bool | None:
    try:
        import olefile
    except ImportError as exc:  # pragma: no cover - declared runtime dependency
        raise OfficeFilePasswordError("Encrypted PowerPoint verification requires olefile.") from exc
    if not path.is_file() or not olefile.isOleFile(str(path)):
        return None
    with olefile.OleFileIO(str(path)) as compound:
        streams = {"/".join(parts) for parts in compound.listdir()}
        suffix = path.suffix.lower()
        if suffix in {".docx", ".xlsx", ".pptx"}:
            protected = "EncryptionInfo" in streams and "EncryptedPackage" in streams
        elif suffix == ".doc" and compound.exists("WordDocument"):
            fib_base = compound.openstream("WordDocument").read(12)
            protected = len(fib_base) >= 12 and bool(int.from_bytes(fib_base[10:12], "little") & 0x0100)
        elif suffix == ".xls":
            workbook_stream = "Workbook" if compound.exists("Workbook") else "Book"
            protected = compound.exists(workbook_stream) and _xls_stream_has_filepass(
                compound.openstream(workbook_stream).read()
            )
        elif suffix == ".ppt" and compound.exists("Current User") and compound.exists("PowerPoint Document"):
            # [MS-PPT] 2.3.2 CurrentUserAtom: encrypted headerToken at offset 12.
            header = compound.openstream("Current User").read(16)
            protected = (len(header) == 16 and struct.unpack_from("<H", header, 2)[0] == 0x0FF6
                and struct.unpack_from("<I", header, 12)[0] == 0xF3D1C4DF)
        else:
            protected = False
    return protected


def _xls_stream_has_filepass(data: bytes) -> bool:
    offset = 0
    while offset + 4 <= len(data):
        record_type, record_size = struct.unpack_from("<HH", data, offset)
        if record_type == 0x002F:
            return True
        offset += 4 + record_size
    return False


def _safe_office_error(exc: Exception) -> str:
    del exc
    return (
        "Microsoft Office could not encrypt and verify the file. "
        "Close the file in Microsoft Office and try again."
    )


def _close_owned_office_resources(
    app: object,
    resources: tuple[tuple[object | None, Callable[[object], None]], ...],
) -> None:
    failures: list[Exception] = []
    for resource, close in resources:
        if resource is None:
            continue
        try:
            close(resource)
        except Exception as exc:
            failures.append(exc)
    try:
        app.Quit()
    except Exception as exc:
        failures.append(exc)
    if failures:
        raise failures[0]
