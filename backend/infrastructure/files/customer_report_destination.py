"""Publish a checked standalone customer copy to an operator-selected folder."""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import os
import stat
from pathlib import Path

from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.office.customer_content_review import is_internal_report
from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles, _checked, _identity, _open
from backend.infrastructure.official_workspace_manifest import stable_folder_identity
from backend.infrastructure.project_library.material_paths import display_path


def _validate_folder(folder: Path, expected: list[int]) -> None:
    if stable_folder_identity(_checked(folder)) != expected:
        raise ReportAuthoringConflict("The save folder changed. Select the internal report again.")


@contextmanager
def _pin_save_folder(folder: Path):
    """Prevent Windows from renaming the destination or an ancestor during publication."""
    if os.name != "nt" or folder == folder.parent:
        yield
        return
    import pywintypes
    import win32con
    import win32file

    try:
        handle = win32file.CreateFile(
            str(folder), 0x0001, win32con.FILE_SHARE_READ | win32con.FILE_SHARE_WRITE,
            None, win32con.OPEN_EXISTING,
            win32con.FILE_FLAG_BACKUP_SEMANTICS | 0x00200000, None,
        )  # FILE_LIST_DIRECTORY and FILE_FLAG_OPEN_REPARSE_POINT
    except pywintypes.error as exc:
        raise ReportAuthoringConflict("Could not protect the report save folder. Check folder access.") from exc
    try:
        yield
    finally:
        handle.Close()


@dataclass(frozen=True)
class SelectedInternalReport:
    path: Path
    folder_identity: list[int]

    @classmethod
    def select(cls, selected: Path, customer_file_name: str):
        source = _checked(selected, document=True)
        if source.name.casefold() == customer_file_name.casefold():
            raise ValueError("Choose an internal report with a filename different from the customer copy.")
        if not source.is_file() or not (identity := stable_folder_identity(source.parent)):
            raise ValueError("Choose an existing internal Word report in a stable folder.")
        return cls(source, identity)

    @contextmanager
    def open(self):
        _validate_folder(self.path.parent, self.folder_identity)
        path = _checked(self.path, document=True)
        with _open(path) as stream:
            before = os.fstat(stream.fileno())
            if not before.st_ino or before.st_nlink != 1 or not stat.S_ISREG(before.st_mode):
                raise ValueError("Choose a saved internal Word report with one location.")
            yield stream
            _validate_folder(self.path.parent, self.folder_identity)
            if (stream.tell() != before.st_size
                    or _identity(before) != _identity(os.fstat(stream.fileno()))
                    or _identity(before) != _identity(_checked(self.path, document=True).stat())):
                raise ValueError("The selected internal report changed while reading it. Select it again.")

    def destination(self, file_name: str):
        _validate_folder(self.path.parent, self.folder_identity)
        target = CustomerReportDestination.inspect(self.path.parent, file_name)
        if target.folder_identity != self.folder_identity:
            raise ReportAuthoringConflict("The save folder changed. Select the internal report again.")
        if target.fingerprint is not None and self.path.samefile(target.path):
            raise ValueError("The customer copy cannot replace the selected internal report.")
        return target


@dataclass(frozen=True)
class CustomerReportDestination:
    path: Path
    folder_identity: list[int]
    fingerprint: str | None

    @property
    def display_path(self) -> Path:
        return display_path(self.path)

    @classmethod
    def inspect(cls, folder: Path, file_name: str):
        folder = _checked(folder)
        if not folder.is_dir() or not (identity := stable_folder_identity(folder)):
            raise ValueError("Choose an existing customer report folder.")
        if Path(file_name).name != file_name:
            raise ValueError("The customer report filename is invalid.")
        path = _checked(folder / file_name, document=True)
        current = cls._read_current(path)
        return cls(path, identity, sha256(current).hexdigest() if current is not None else None)

    @staticmethod
    def _read_current(path):
        try:
            return LiveReportFiles().read(path)
        except FileNotFoundError:
            return None

    def validate(self, *, archive_previous: bool = True):
        _validate_folder(self.path.parent, self.folder_identity)
        current = self._read_current(self.path)
        fingerprint = sha256(current).hexdigest() if current is not None else None
        if fingerprint != self.fingerprint:
            raise ReportAuthoringConflict("The save location or customer report changed. Review the destination again.")
        if not archive_previous and current is not None and is_internal_report(current):
            raise ValueError("The same-name file is an internal report. Direct overwrite is unavailable.")

    def publish(self, staged: Path, *, archive_previous: bool = True) -> tuple[str, str | None]:
        content = staged.read_bytes()
        with _pin_save_folder(self.path.parent):
            self.validate()
            history = self.path.parent / "History" / "Customer Reports" / self.path.stem if archive_previous else None
            backup = LiveReportFiles().publish(self.path, content, self.fingerprint, history, allow_nested_history=True)
        return str(self.display_path), str(display_path(backup)) if backup else None
