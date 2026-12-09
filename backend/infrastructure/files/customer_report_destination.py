"""Publish a checked standalone customer copy to an operator-selected folder."""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from backend.domain.report_authoring import ReportAuthoringConflict
from backend.infrastructure.office.report_authoring.live_files import LiveReportFiles, _checked
from backend.infrastructure.official_workspace_manifest import stable_folder_identity
from backend.infrastructure.project_library.material_paths import display_path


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
        return cls(path, identity, cls._fingerprint(path))

    @staticmethod
    def _fingerprint(path):
        try:
            return sha256(LiveReportFiles().read(path)).hexdigest()
        except FileNotFoundError:
            return None

    def validate(self):
        if (stable_folder_identity(_checked(self.path.parent)) != self.folder_identity
                or self._fingerprint(self.path) != self.fingerprint):
            raise ReportAuthoringConflict("The save location or customer report changed. Review the destination again.")

    def publish(self, staged: Path) -> tuple[str, str | None]:
        self.validate()
        history = self.path.parent / "History" / "Customer Reports" / self.path.stem
        backup = LiveReportFiles().publish(self.path, staged.read_bytes(), self.fingerprint,
                                           history, allow_nested_history=True)
        return str(self.display_path), str(display_path(backup)) if backup else None
