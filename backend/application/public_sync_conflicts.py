"""Apply an operator's selected missing-file resolutions to the verified project pair."""
from __future__ import annotations

import hashlib
import json
import stat
from dataclasses import dataclass, replace
from pathlib import Path, PureWindowsPath
from uuid import uuid4

from backend.infrastructure.files.windows_io_path import public_path_error, windows_io_path

from backend.application.public_folder_workflow_service import (
    PublicFolderWorkflowBlockedError, PublicFolderWorkflowError, PublicFolderWorkflowFileRecord,
    PublicFolderWorkflowItem, _directory_identity, _file_item, _now, _safe_child, _same_path,
    _is_local_sync_history, _sync_file_item,
)


def _relative_file(value: str) -> Path:
    parts = value.replace("\\", "/").split("/")
    if any(not p or p in {".", ".."} or p.endswith((" ", ".")) or PureWindowsPath(p).is_reserved()
           or any(c in '<>:"|?*' or ord(c) < 32 for c in p) for p in parts):
        raise PublicFolderWorkflowBlockedError("请选择项目目录中的文件。")
    relative = Path(*parts)
    if _is_local_sync_history(relative):
        raise PublicFolderWorkflowBlockedError("Local project History is excluded from public sync.")
    return relative


_PARENT_REVIEW = "公共文件夹已移走或发生变更。请从工作台打开项目公共目录核对。"


def _parent_identity(path):
    try:
        return _directory_identity(path)
    except (OSError, PublicFolderWorkflowError):
        return None


def _review_digest(values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode("utf-8")).hexdigest()[:32]


def restore_token(project_id, local_root, public_root, identities, parent_identity, file, previous):
    # Independent 128-bit digests distinguish a new destination from a local edit that can be reviewed again.
    context = [project_id, str(local_root), str(public_root), identities, parent_identity, file.relative_path.as_posix(),
               previous.operation_id, previous.local_fingerprint, previous.public_fingerprint]
    return _review_digest(context) + _review_digest([file.local_fingerprint])


def missing_file_review(project_id, local_root, public_root, identities, file, previous):
    parent = _parent_identity(file.public_path.parent)
    if parent is None:
        return replace(file, message=_PARENT_REVIEW)
    return replace(file, restore_token=restore_token(project_id, local_root, public_root, identities, parent, file, previous))


@dataclass(frozen=True)
class RestoreOutcome:
    relative_path: Path
    status: str
    message: str
    item: PublicFolderWorkflowItem | None = None


class PublicSyncConflictReview:
    def __init__(self, base, repository, gateway):
        self.base = base
        self.project_id = base.project_id
        self.local = base.local_official_folder_path
        self.public = base.public_open_path
        self.repository = repository
        self.gateway = gateway
        self.identities = self._root_ids()

    def _root_ids(self):
        return _directory_identity(self.local), _directory_identity(self.public)

    def _check_paths(self, relative):
        if (self.identities != self._root_ids() or not _safe_child(self.local, self.local / relative)
                or not _safe_child(self.base.public_root, self.public / relative)):
            raise PublicFolderWorkflowBlockedError("项目目录或文件位置已变化。请重新检查关联目录。")

    def _inspect(self, relative):
        self._check_paths(relative)
        local, public = self.local / relative, self.public / relative
        if not windows_io_path(local).is_file():
            raise PublicFolderWorkflowBlockedError("本地文件已移走或无法读取。")
        local_sha = self.gateway.fingerprint(local)
        try:
            public_info = windows_io_path(public).lstat()
        except FileNotFoundError:
            public_sha = None
        else:
            if not stat.S_ISREG(public_info.st_mode):
                raise PublicFolderWorkflowBlockedError("公共位置已被其他类型的文件或目录占用。")
            public_sha = self.gateway.fingerprint(public)
        previous = self.repository.get_file(self.project_id, relative)
        file = _sync_file_item(relative, local, public, previous, local_sha, public_sha)
        parent = _parent_identity(public.parent)
        token = None
        if parent is not None and previous is not None and _same_path(previous.public_path, public):
            token = restore_token(self.project_id, self.local, self.public, self.identities, parent, file, previous)
        if file.reason == "public_missing":
            file = replace(file, restore_token=token, message=file.message if token else _PARENT_REVIEW)
        return file, token, parent

    def recheck(self, names: list[str]) -> list[RestoreOutcome]:
        outcomes = []
        for name in names:
            relative = _relative_file(name)
            try:
                file, _, _ = self._inspect(relative)
            except (OSError, ValueError, RuntimeError) as exc:
                outcomes.append(RestoreOutcome(relative, "blocked", f"无法核对文件。{public_path_error(exc)}"))
                continue
            if file.reason == "public_missing":
                status = "changed" if file.restore_token else "blocked"
                message = "公共目录缺少此文件。" if file.restore_token else file.message
                outcomes.append(RestoreOutcome(relative, status, message, file))
            else:
                outcomes.append(self._classify_existing(file))
        return outcomes

    def inspect_location(self, name, location):
        relative = _relative_file(name)
        file, _, _ = self._inspect(relative)
        if location == "public_parent" and file.reason == "public_missing":
            target = file.public_path.parent
            if not windows_io_path(target).is_dir():
                raise PublicFolderWorkflowBlockedError("公共文件夹已移走。请从工作台打开项目公共目录核对。")
        elif (location in {"local_file", "public_file"} and file.public_fingerprint is not None
              and file.public_fingerprint != file.local_fingerprint):
            target = file.local_path if location == "local_file" else file.public_path
        else:
            raise PublicFolderWorkflowBlockedError("文件状态已变化。请重新检查后查看。")
        self._check_paths(relative)
        return target

    def restore(self, selections, save_operation, commit):
        if not selections:
            raise PublicFolderWorkflowBlockedError("请先选择需要补回的文件。")
        selected = [(_relative_file(name), token) for name, token in selections]
        if len({p.as_posix().casefold() for p, _ in selected}) != len(selected):
            raise PublicFolderWorkflowBlockedError("同一文件只能选择一次。")
        operation_id = uuid4().hex
        outcomes = []
        audit = []
        for relative, reviewed_token in selected:
            try:
                outcome, file = self._restore_one(relative, reviewed_token)
            except (OSError, ValueError, RuntimeError) as exc:
                detail = public_path_error(exc)
                outcome = RestoreOutcome(relative, "blocked", f"未补回，请核对文件和公共目录。{detail}")
                file = _file_item(relative, self.local / relative, self.public / relative, "conflict", "conflict", detail)
            outcomes.append(outcome)
            if outcome.status == "restored" or (outcome.status == "current" and file.action == "reconcile"):
                try:
                    self.repository.save_file(PublicFolderWorkflowFileRecord(
                        self.project_id, relative, file.public_path, file.local_fingerprint,
                        file.local_fingerprint, _now(), operation_id))
                except Exception as exc:
                    raise PublicFolderWorkflowError("文件可能已补回，但同步记录保存失败。请保留公共文件并重新检查。") from exc
            audit.append(replace(file, action=outcome.status, status=outcome.status, message=outcome.message))
        successful = sum(o.status in {"restored", "current"} for o in outcomes)
        status = "completed" if successful == len(outcomes) else "partial" if successful else "failed"
        review_hash = hashlib.sha256(json.dumps([(p.as_posix(), token) for p, token in selected]).encode("utf-8")).hexdigest()
        reviewed = replace(self.base, operation_type="restore_missing", preview_hash=review_hash, items=tuple(audit))
        try:
            save_operation(operation_id, reviewed, status, None, [], outcomes=tuple(audit))
            commit()
        except Exception as exc:
            raise PublicFolderWorkflowError("补回记录保存失败。已存在的文件已保留，请重新检查。") from exc
        return outcomes

    def _restore_one(self, relative, reviewed_token):
        file, token, parent = self._inspect(relative)
        if file.reason != "public_missing":
            # An already returned identical copy can be acknowledged read-only on any retry.
            # Only a selection for the reviewed baseline can authorize its reconciliation.
            if file.action == "reconcile" and token != reviewed_token:
                file = replace(file, action="skip")
            return self._classify_existing(file), file
        if not token or token[:32] != reviewed_token[:32]:
            return RestoreOutcome(relative, "blocked", _PARENT_REVIEW), file
        if token != reviewed_token:
            return RestoreOutcome(relative, "changed", "本地文件已变化。请重新确认。", file), file
        self._check_paths(relative)
        try:
            self.gateway.copy_new_file(file.local_path, file.public_path,
                                       expected_source_fingerprint=file.local_fingerprint,
                                       expected_root=(self.public, self.identities[1]),
                                       expected_parent_identity=parent)
        except (OSError, RuntimeError):
            fresh, fresh_token, fresh_parent = self._inspect(relative)
            if fresh_parent != parent:
                return RestoreOutcome(relative, "blocked", _PARENT_REVIEW), fresh
            if fresh.reason != "public_missing":
                if fresh.action == "reconcile" and fresh_token != reviewed_token:
                    fresh = replace(fresh, action="skip")
                return self._classify_existing(fresh), fresh
            if not fresh_token or fresh_token[:32] != token[:32]:
                return RestoreOutcome(relative, "blocked", _PARENT_REVIEW), fresh
            if fresh_token != token:
                return RestoreOutcome(relative, "changed", "本地文件已变化。请重新确认。", fresh), fresh
            raise
        return RestoreOutcome(relative, "restored", "已从本地补回。"), file

    @staticmethod
    def _classify_existing(file):
        if file.action in {"skip", "reconcile"} and file.public_fingerprint == file.local_fingerprint:
            return RestoreOutcome(file.relative_path, "current", "公共目录已有相同文件。")
        if file.public_fingerprint is not None and file.public_fingerprint != file.local_fingerprint:
            # Someone returned a different file. Restore authority never implies update authority.
            compare = replace(file, reason="content_differs", action="conflict", status="conflict", restore_token=None)
            return RestoreOutcome(file.relative_path, "changed", "公共目录已有不同内容，已保留。", compare)
        return RestoreOutcome(file.relative_path, "blocked", "原同步关联已变化。请重新检查。")
