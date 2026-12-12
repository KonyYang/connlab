"""Issue short-lived, single-use input handles before starting a Word download job."""
from contextlib import nullcontext
from dataclasses import dataclass, field
from functools import partial
from hashlib import file_digest, sha256
from io import BytesIO
from pathlib import Path
import shutil
from tempfile import mkdtemp
from threading import Lock, Timer
import time
from typing import BinaryIO
from uuid import uuid4

from backend.domain.report_authoring import ReportAuthoringConflict

LOCAL_CUSTOMER_SAVE = "tools-save"
_MAX_REVIEW_SNAPSHOT_BYTES = 32 * 1024 * 1024
_MAX_REVIEW_SNAPSHOTS = 2
_REVIEW_SNAPSHOT_SECONDS = 300


def _document_options(scope):
    if scope == LOCAL_CUSTOMER_SAVE:
        return {"preserve_temperature_results": True, "select_samples": True}
    if scope == "tools" or scope.startswith("project:"):
        return {"preserve_temperature_results": True}
    return {}


@dataclass
class _Input:
    source: BinaryIO
    job_parent: Path
    file_name: str
    digest: str
    choices: object
    scope: str
    expires: float
    selected_source: object | None = None
    operation: str | None = None
    destination: object | None = None
    destination_id: str | None = None
    snapshot: bytes | None = None
    snapshot_timer: Timer | None = None
    lock: Lock = field(default_factory=Lock)


class CustomerDownloadInputs:
    def __init__(self, inspect_document, prepare_document, clock=time.monotonic, *, inspect_snapshot=None):
        self._inspect = inspect_document
        self._inspect_snapshot = inspect_snapshot
        self._prepare = prepare_document
        self._clock = clock
        self._lock = Lock()
        self._inputs = {}
        self._snapshot_count = 0

    def _forget_snapshot(self, item):
        # Called with the registry lock held, independently of the input lock.
        if item.snapshot_timer is not None:
            item.snapshot_timer.cancel()
            item.snapshot_timer = None
            item.snapshot = None
            self._snapshot_count -= 1

    def _release_snapshot(self, item):
        with self._lock:
            self._forget_snapshot(item)

    def _retain_snapshot(self, item, snapshot):
        if (not snapshot or len(snapshot) > _MAX_REVIEW_SNAPSHOT_BYTES
                or self._snapshot_count >= _MAX_REVIEW_SNAPSHOTS):
            return
        timer = Timer(_REVIEW_SNAPSHOT_SECONDS, self._release_snapshot, args=(item,))
        timer.daemon = True
        item.snapshot = snapshot
        item.snapshot_timer = timer
        self._snapshot_count += 1
        try:
            timer.start()
        except RuntimeError:
            self._forget_snapshot(item)

    def _prune(self):
        expired = []
        with self._lock:
            for key, item in list(self._inputs.items()):
                if item.expires <= self._clock() and item.lock.acquire(blocking=False):
                    self._inputs.pop(key)
                    self._forget_snapshot(item)
                    expired.append(item)
        for item in expired:
            try:
                item.source.close()
            finally:
                item.lock.release()

    def inspect(self, source, file_name, choices, scope, job_parent, *, selected_source=None):
        self._prune()
        local = scope == LOCAL_CUSTOMER_SAVE
        options = _document_options(scope)
        with self._lock:
            can_snapshot = self._snapshot_count < _MAX_REVIEW_SNAPSHOTS
        snapshot = None
        if self._inspect_snapshot is not None and scope in {"tools", LOCAL_CUSTOMER_SAVE} and can_snapshot:
            review, snapshot = self._inspect_snapshot(source, max_snapshot_bytes=_MAX_REVIEW_SNAPSHOT_BYTES, **options)
        else:
            review = self._inspect(source, **options)
        digest = review["source_sha256"]
        item = _Input(source, job_parent, file_name, digest, choices, scope, self._clock() + 3600, selected_source)
        key = uuid4().hex
        saved = choices.read(scope, digest)
        if local:
            saved = {**saved, **{field["id"]: "keep" for field in review["fields"] if field["kind"] == "sample"}}
        with self._lock:
            self._inputs[key] = item
            self._retain_snapshot(item, snapshot)
        return {**review, "decisions": saved, "input_id": key}

    def _claim(self, key):
        self._prune()
        with self._lock:
            item = self._inputs.get(key)
            if not item:
                raise LookupError("This report selection expired. Choose the internal report again.")
            # Claim before pruning can remove the folder. Refuse concurrent duplicates.
            if not item.lock.acquire(blocking=False):
                raise ValueError("This customer report is being prepared. Retry in a moment.")
        return item

    def destination(self, key, directory, inspect_destination, *, choose_folder=False):
        item = self._claim(key)
        try:
            if item.scope != LOCAL_CUSTOMER_SAVE or item.operation:
                raise ValueError("Choose an internal report for local saving first.")
            if item.selected_source is not None:
                if choose_folder:
                    raise ValueError("The customer report is saved beside the selected internal report.")
                target = item.selected_source.destination(item.file_name)
            else:
                previous = item.destination.display_path.parent if item.destination else None
                folder = directory(previous)
                if folder is None:
                    return None
                target = inspect_destination(folder, item.file_name)
            item.destination = target
            item.destination_id = uuid4().hex
            return {"id": item.destination_id, "path": str(target.display_path), "exists": target.fingerprint is not None}
        finally:
            item.lock.release()

    def _prepare_input(self, item, output, decisions):
        snapshot = item.snapshot
        source = nullcontext(item.source)
        digest = item.digest
        if snapshot is not None:
            item.source.seek(0)
            if file_digest(item.source, "sha256").hexdigest() != digest:
                raise ValueError("The internal report changed. Review the current file before generating.")
            source = BytesIO(snapshot)
            digest = sha256(snapshot).hexdigest()
        with source as readable:
            self._prepare(readable, output, decisions, expected_source_sha256=digest, **_document_options(item.scope))

    def generate(self, key, decisions, template, jobs, validate_source=None, *,
                 allow_local=False, destination_id=None, replace=False, archive_previous=True):
        item = self._claim(key)
        try:
            local = item.scope == LOCAL_CUSTOMER_SAVE
            if local and not allow_local:
                raise PermissionError("Save the customer report from ConnLab on this computer.")
            if item.operation:
                return jobs.read(item.operation)
            destination = item.destination if local else None
            if not archive_previous and (item.selected_source is None or not replace
                                         or destination is None or destination.fingerprint is None):
                raise ReportAuthoringConflict("Confirm direct overwrite for an existing customer report.")
            if local:
                if destination is None or item.destination_id != destination_id:
                    raise ReportAuthoringConflict("Review the customer report destination before generating.")
                if destination.fingerprint is not None and not replace:
                    raise ReportAuthoringConflict("Confirm how to replace the existing customer report.")
                destination.validate(archive_previous=archive_previous)
            if validate_source:
                validate_source(item.scope, item.digest)
            root = None
            try:
                try:
                    root = Path(mkdtemp(prefix="cr-out-", dir=item.job_parent))
                    prepared = root / "prepared.docx"
                    self._prepare_input(item, prepared, decisions)
                finally:
                    self._release_snapshot(item)
                item.choices.remember(item.scope, item.digest, decisions)
                job = jobs.start(root=root, source_path=prepared, template_path=template,
                                 output_path=root / "customer.docx", download_name=item.file_name,
                                 lineage_sha256=item.digest,
                                 **({"publish": partial(destination.publish, archive_previous=archive_previous)}
                                    if destination else {}))
            except Exception:
                if root is not None:
                    shutil.rmtree(root, ignore_errors=True)
                raise
            item.operation = job["operation_id"]
            item.source.close()
            return job
        finally:
            item.lock.release()

    def discard(self, key):
        with self._lock:
            item = self._inputs.get(key)
            if not item:
                return
            self._forget_snapshot(item)
            if not item.lock.acquire(blocking=False):
                return
            self._inputs.pop(key)
        try:
            item.source.close()
        finally:
            item.lock.release()
