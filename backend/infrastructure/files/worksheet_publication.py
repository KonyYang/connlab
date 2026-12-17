"""Short-lived local proof of a specific staged worksheet file, outside portable assets."""
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import tempfile

from backend.application.current_report_update_service import CurrentReportFileConflictError
from backend.domain.report_authoring import ReportAuthoringConflict
from .report_delivery_receipt import identity, safe_path


def _digest(data):
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class WorksheetPublication:
    """One reserved report revision per project. A committed revision cannot replay this intent."""

    def __init__(self, data_dir, project_id, revision):
        key = _digest([project_id, revision])
        self.path = data_dir / 'worksheet_publications' / (key + '.json')

    def stage(self, file, receipt):
        # A same-text manual copy (even the identical retained package) has a different file ID.
        receipt = dict(receipt, identity=identity(file))
        raw = json.dumps(dict(receipt=receipt, checksum=_digest(receipt)), ensure_ascii=False).encode()
        if len(raw) > 2 * 1024 * 1024:
            raise ReportAuthoringConflict('Save fewer rows together to retain a recoverable worksheet receipt.')
        path = safe_path(self.path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix='.worksheet-', dir=path.parent)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)

    def read(self):
        try:
            with safe_path(self.path).open('rb') as stream:
                data = json.loads(stream.read(2 * 1024 * 1024 + 1))
            if data['checksum'] != _digest(data['receipt']):
                raise ValueError('checksum')
            return data['receipt']
        except FileNotFoundError:
            return None
        except (ValueError, TypeError, KeyError) as exc:
            raise ReportAuthoringConflict('The pending worksheet receipt is damaged. Keep both Word versions for review.') from exc

    @staticmethod
    def installed(path, receipt):
        try:
            return identity(safe_path(path)) == receipt['identity']
        except FileNotFoundError:
            return False

    def discard_uninstalled(self, path):
        try:
            receipt = self.read()
            if receipt and not self.installed(path, receipt):
                self.clear()
        except (OSError, ValueError, CurrentReportFileConflictError):
            logging.getLogger(__name__).warning('Could not check interrupted worksheet staging.', exc_info=True)

    def clear(self):
        try:
            safe_path(self.path).unlink(missing_ok=True)
        except (OSError, ValueError, CurrentReportFileConflictError):
            # The receipt is addressed by the now superseded revision. Never retry a
            # committed publication solely because a local cleanup failed.
            logging.getLogger(__name__).warning('Could not remove superseded worksheet receipt.', exc_info=True)
