"""Publish a reviewed Word version without exposing partial writes or replacing unseen edits."""
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import stat
import subprocess
import tempfile
from time import sleep
from uuid import uuid4

from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.files.windows_shell_open import launch_shell_parent_with_selection
from backend.infrastructure.project_library.material_paths import display_path, material_io_path, shell_path


_CHANGED = 'The project report changed. Refresh and compare your edits before saving.'
_BUSY = 'The report is in use. Save and close it in Word, then retry.'
_LIMIT = 50 * 1024 * 1024


def _checked(path, *, document=False):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise ReportAuthoringConflict('Select a fixed, absolute project location.')
    path = material_io_path(path)
    display_path(path)
    if os.name == 'nt' and any(':' in part for part in path.parts[1:]):
        raise ReportAuthoringConflict('Select a regular project file or folder.')
    if document and (path.suffix.casefold() != '.docx' or path.name.startswith('~')):
        raise ReportAuthoringConflict('Select the project Word report (.docx).')
    for entry in (*reversed(path.parents), path):
        try:
            info = entry.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ReportAuthoringConflict('The report or history path is redirected. Check the project location.')
        if entry == path and document and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
            raise ReportAuthoringConflict('The report must be a regular file with one location.')
    return path


def _history(path, root, *, allow_nested=False):
    root = _checked(root)
    if not allow_nested and root.is_relative_to(path.parent):
        raise ReportAuthoringConflict('Keep report history in the local workspace outside the project folder.')
    return root


def _identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _open(path, *, publishing=False, allow_writes=False):
    if os.name != 'nt':
        return path.open('rb')
    import ctypes
    import msvcrt
    import pywintypes
    import win32con as flags
    import win32file

    # Word replaces a file on Save. Allow that during reads, but hold a deny-write
    # handle with DELETE access throughout publication. ReplaceFile needs share-delete.
    access = flags.GENERIC_READ | (flags.DELETE if publishing else 0)
    share = flags.FILE_SHARE_READ | flags.FILE_SHARE_DELETE | (flags.FILE_SHARE_WRITE if allow_writes else 0)
    try:
        handle = win32file.CreateFile(str(path), access, share, None, flags.OPEN_EXISTING,
                                      0x00200000, None)  # FILE_FLAG_OPEN_REPARSE_POINT
    except pywintypes.error as exc:
        raise ctypes.WinError(exc.winerror) from exc
    try:
        descriptor = msvcrt.open_osfhandle(int(handle), os.O_RDONLY | os.O_BINARY)
    except BaseException:
        handle.Close()
        raise
    handle.Detach()
    return os.fdopen(descriptor, 'rb')


def _read(path, stream):
    before = os.fstat(stream.fileno())
    if not before.st_ino or before.st_nlink != 1 or not stat.S_ISREG(before.st_mode):
        raise ReportAuthoringConflict('The report is not a single regular file.')
    if before.st_size > _LIMIT:
        raise ReportAuthoringConflict('The report exceeds 50 MB. Check the document size in Word.')
    data = stream.read(_LIMIT + 1)
    after = os.fstat(stream.fileno())
    if not data or len(data) != before.st_size or not (
            _identity(before) == _identity(after) == _identity(_checked(path).stat())):
        raise ReportAuthoringConflict(_CHANGED)
    return data


def _expect(data, expected):
    if sha256(data).hexdigest() != expected:
        raise ReportAuthoringConflict(_CHANGED)


@contextmanager
def _staged(folder, content):
    fd, name = tempfile.mkstemp(dir=folder, prefix='.cl-', suffix='.tmp')
    stage = Path(name)
    owner = os.fstat(fd)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        yield stage
    finally:
        if stage.exists():
            _remove_owned(stage, owner)


def _remove_owned(path, owner):
    if not owner.st_ino or not os.path.samestat(path.lstat(), owner):
        raise ReportAuthoringConflict(f'The temporary file changed. Keep {display_path(path)} and check the folder.')
    path.unlink()


def _install_new(stage, path):
    if os.name == 'nt':
        stage.rename(path)  # Windows rename never replaces an existing target.
    else:
        os.link(stage, path)
        stage.unlink()


def _retain(root, content):
    root.mkdir(parents=True, exist_ok=True)
    target = _checked(root / (sha256(content).hexdigest() + '.docx'), document=True)
    if not target.exists():
        with _staged(root, content) as stage:
            try:
                _install_new(stage, target)
            except FileExistsError:
                pass  # The winning backup must still match below.
    with _open(target) as stream:
        if _read(target, stream) != content:
            raise ReportAuthoringConflict('The saved report backup changed. Check History/Report before retrying.')
    return display_path(target)


def _retain_named(root, name, content):
    root.mkdir(parents=True, exist_ok=True)
    stem = Path(name).stem
    with _staged(root, content) as stage:
        owner = stage.lstat()
        for index in range(10000):
            suffix = f' ({index})' if index else ''
            target = _checked(root / f'{stem}{suffix}.docx', document=True)
            try:
                _install_new(stage, target)
            except FileExistsError:
                continue
            with _open(target) as stream:
                if _read(target, stream) != content:
                    raise ReportAuthoringConflict('The archived report could not be verified. The original file was kept.')
            return target, owner
    raise ReportAuthoringConflict('Too many files share this report name in History. Review the archive folder.')


def _swap(path, stage, displaced):
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes

        replace = ctypes.WinDLL('kernel32', use_last_error=True).ReplaceFileW
        replace.argtypes = [wintypes.LPCWSTR] * 3 + [wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
        replace.restype = wintypes.BOOL
        if not replace(str(path), str(stage), str(displaced), 0, None, None):
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        # Portable test hosts have no ReplaceFileW. Never clobber a racing create.
        path.rename(displaced)
        _install_new(stage, path)


def _replace(path, stage, reviewed, content, root, *, recovering=False, expected_identity=None):
    displaced = path.with_name('.cl-' + uuid4().hex + '.tmp')
    try:
        with _open(path, publishing=True) as stream:
            before = os.fstat(stream.fileno())
            if (_read(path, stream) != reviewed or expected_identity is not None
                    and (before.st_dev, before.st_ino) != tuple(expected_identity)):
                raise ReportAuthoringConflict(_CHANGED)
            _swap(path, stage, displaced)
        # A different file can be renamed over a share-delete handle between the
        # last check and ReplaceFile. Inspect the actual displaced bytes, not the handle.
        with _open(displaced) as stream:
            actual = _read(displaced, stream)
            owner = os.fstat(stream.fileno())
        if actual != reviewed or expected_identity is not None and (owner.st_dev, owner.st_ino) != tuple(expected_identity):
            recovery_copy = _retain(root, actual) if root is not None else display_path(displaced)
            if recovering:
                raise ReportAuthoringConflict(f'Another edit arrived during recovery. Review {recovery_copy}.')
            with _staged(path.parent, actual) as restore:
                _replace(path, restore, content, actual, root, recovering=True)
            _remove_owned(displaced, owner)
            raise ReportAuthoringConflict(_CHANGED)
        # A disappearing history volume must never leave the replacement as the only version.
        if root is not None:
            _retain(root, reviewed)
        _remove_owned(displaced, owner)
    except (OSError, ReportAuthoringConflict) as exc:
        if displaced.exists() and not path.exists():
            # ReplaceFile can fail after moving the old file out of the way.
            # Restore only those exact bytes, and only into an empty slot.
            try:
                with _open(displaced) as stream:
                    original = _read(displaced, stream)
                if original == reviewed:
                    _install_new(displaced, _checked(path, document=True))
            except (OSError, ReportAuthoringConflict) as recovery:
                raise ReportAuthoringConflict(
                    f'Save interrupted. Keep {display_path(displaced)} and check the project location before retrying.'
                ) from recovery
        if displaced.exists():
            raise ReportAuthoringConflict(
                f'Publication was interrupted. Keep {display_path(displaced)} for recovery and check the project report.'
            ) from exc
        raise


def replace_verified_word_stage(path, stage, *, expected_sha256, expected_identity, candidate_sha256):
    """Install an owned Word stage and verify the exact prior file that was displaced."""
    path = _checked(path, document=True)
    stage = _checked(stage)
    if path.parent != stage.parent:
        raise ReportAuthoringConflict("Keep the verified working copy in the application folder during publication.")
    with _open(path) as stream:
        reviewed = _read(path, stream)
    _expect(reviewed, expected_sha256)
    candidate = stage.read_bytes()
    if sha256(candidate).hexdigest() != candidate_sha256:
        raise ReportAuthoringConflict("The verified candidate changed before publication.")
    _replace(path, stage, reviewed, candidate, None, expected_identity=expected_identity)


class LiveReportFiles:
    def read(self, path: Path) -> bytes:
        for attempt in range(3):
            try:
                source = _checked(path, document=True)
                try:
                    stream = _open(source)
                except PermissionError:
                    # Word may keep its write handle after saving. Accept two matching
                    # snapshots even when the filesystem delays its last-write timestamp.
                    with _open(source, allow_writes=True) as stream:
                        first = _read(source, stream)
                    sleep(0.05)
                    with _open(source, allow_writes=True) as stream:
                        if first != _read(source, stream):
                            raise ReportAuthoringConflict(_CHANGED)
                    return first
                with stream:
                    return _read(source, stream)
            except (FileNotFoundError, PermissionError, ReportAuthoringConflict) as exc:
                if attempt == 2:
                    if isinstance(exc, PermissionError):
                        raise ReportAuthoringConflict(_BUSY) from exc
                    raise
                sleep(0.05 * (attempt + 1))

    def busy(self, path: Path) -> bool:
        source = _checked(path, document=True)
        try:
            with _open(source, publishing=True):
                return not bool(source.stat().st_mode & stat.S_IWRITE)
        except PermissionError:
            return True

    def backup(self, path: Path, expected_sha256: str, history_root: Path) -> Path:
        source = _checked(path, document=True)
        data = self.read(source)
        _expect(data, expected_sha256)
        return _retain(_history(source, history_root), data)

    def publish(self, path: Path, content: bytes, expected_sha256: str | None, history_root: Path | None,
                *, allow_nested_history=False, on_staged=None, preserve_history_name=False,
                expected_target_identity=None) -> Path | None:
        target = _checked(path, document=True)
        root = _history(target, history_root, allow_nested=allow_nested_history) if history_root is not None else None
        if not 0 < len(content) <= _LIMIT:
            raise ReportAuthoringConflict('The new report is empty or exceeds 50 MB.')
        try:
            if expected_sha256 is None:
                with _staged(target.parent, content) as stage:
                    if on_staged:
                        on_staged(stage)
                    _install_new(stage, _checked(target, document=True))
                if self.read(target) != content:
                    raise ReportAuthoringConflict(_CHANGED)
                return None
            old = self.read(target)
            _expect(old, expected_sha256)
            if expected_target_identity is not None and self.archive_facts(target)['identity'] != expected_target_identity:
                raise ReportAuthoringConflict(_CHANGED)
            file_id = expected_target_identity[:2] if expected_target_identity is not None else None
            if old == content and not preserve_history_name:
                return None
            if preserve_history_name:
                if root is None:
                    raise ReportAuthoringConflict('The report History location is unavailable.')
                return self._publish_with_named_history(target, content, old, root, on_staged, file_id)
            saved = _retain(root, old) if root is not None else None
            with _staged(target.parent, content) as stage:
                if on_staged:
                    on_staged(stage)
                _replace(target, stage, old, content, root, expected_identity=file_id)
            if self.read(target) != content:
                raise ReportAuthoringConflict(_CHANGED)
            return saved
        except FileExistsError as exc:
            raise ReportAuthoringConflict('A report already exists. Refresh and choose the existing report.') from exc
        except PermissionError as exc:
            folders = 'the report folder' if root is None else 'the project and history folders'
            raise ReportAuthoringConflict(_BUSY + f' Check write access to {folders}.') from exc

    def _publish_with_named_history(self, target, content, original, root, on_staged, file_id):
        archive, owner = _retain_named(root, target.name, original)
        try:
            with _staged(target.parent, content) as stage:
                if on_staged:
                    on_staged(stage)
                _replace(target, stage, original, content, None, expected_identity=file_id)
            if self.read(target) != content:
                raise ReportAuthoringConflict(_CHANGED)
        except (OSError, ReportAuthoringConflict):
            # Only remove our new archive when the reviewed file is still available.
            # If the destination is unknown, History holds the proven recovery copy.
            try:
                if self.read(target) == original and self.read(archive) == original:
                    _remove_owned(archive, owner)
            except (OSError, ReportAuthoringConflict):
                import logging
                logging.getLogger(__name__).warning('Could not reconcile the new report archive.', exc_info=True)
            raise
        return display_path(archive)

    def archive_facts(self, path: Path) -> dict:
        """Read one exact regular Word file under the publication share mode."""
        source = _checked(path, document=True)
        try:
            with _open(source, publishing=True) as stream:
                data = _read(source, stream)
                identity = _identity(os.fstat(stream.fileno()))
        except PermissionError as exc:
            raise ReportAuthoringConflict(_BUSY) from exc
        return {'sha256': sha256(data).hexdigest(), 'identity': list(identity)}

    def move_archive(self, source: Path, target: Path, expected: dict) -> None:
        """Move reviewed bytes into an empty slot, without copying over an arrival."""
        self._move_archive(source, target, expected, recovering=False)

    def _move_archive(self, source, target, expected, *, recovering):
        from backend.infrastructure.files.public_folder_workflow_gateway import _rename_directory_no_replace

        source = _checked(source, document=True)
        target = _checked(target, document=True)
        try:
            with _open(source, publishing=True) as stream:
                _expect(_read(source, stream), expected['sha256'])
                if list(_identity(os.fstat(stream.fileno()))) != expected['identity']:
                    raise ReportAuthoringConflict(_CHANGED)
                if not target.parent.is_dir() or source.stat().st_dev != target.parent.stat().st_dev:
                    raise ReportAuthoringConflict('Keep the revision archive on the project file volume.')
                checked = _checked(source, document=True)
                if list(_identity(checked.lstat())) != expected['identity']:
                    raise ReportAuthoringConflict(_CHANGED)
                _rename_directory_no_replace(checked, _checked(target, document=True))
        except FileExistsError as exc:
            raise ReportAuthoringConflict('The destination is occupied. Both files were kept.') from exc
        except PermissionError as exc:
            raise ReportAuthoringConflict(_BUSY) from exc
        captured = self.archive_facts(target)
        if captured != expected:
            if not recovering and not source.exists():
                # A share-delete handle cannot stop an external rename over the
                # source pathname. Put the newly captured file back only if empty.
                self._move_archive(target, source, captured, recovering=True)
            raise ReportAuthoringConflict('A report changed during archival. Keep both locations for recovery.')

    def open_editable(self, path: Path) -> None:
        target = _checked(path, document=True)
        if not target.stat().st_mode & stat.S_IWRITE:
            raise ReportAuthoringConflict('The report is read-only. Check the project folder permissions.')
        if os.name != 'nt':
            raise OSError('Opening the report requires Microsoft Word on Windows.')
        try:
            os.startfile('WINWORD.EXE', arguments=subprocess.list2cmdline([shell_path(display_path(target))]))
        except OSError as exc:
            raise OSError('Could not open the project report. Check Microsoft Word and the project location.') from exc

    def show_in_folder(self, path: Path) -> None:
        target = _checked(path, document=True)
        target.stat()
        if os.name != 'nt':
            raise OSError('Showing the project folder requires Windows.')
        launch_shell_parent_with_selection(shell_path(display_path(target)))
