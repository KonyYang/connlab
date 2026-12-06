"""Application settings for the ConnLab backend."""

from __future__ import annotations

import os
import json
import tempfile
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path


DEFAULT_LOG_LEVEL = "INFO"
_DEFAULT_ADMIN_CONFIG_BYTES = b'[ltr_workbook]\nmodify_password = "DGLAB"\n'


@dataclass(frozen=True, slots=True)
class LtrWorkbookSettings:
    """Runtime settings for the optional external LTR workbook."""

    path: Path | None = None
    mode: str = "local_only"
    write_enabled: bool = False
    lock_dir: Path | None = None
    lock_timeout_seconds: int = 120
    backup_dir: Path | None = None
    backup_retention_count: int = 30
    backup_retention_days: int = 30
    backup_retention_max_mb: int = 500
    modify_password: str | None = None
    require_operator_confirmation_for_year_sheet_bootstrap: bool = True
    allow_system_assisted_create_year_sheet: bool = False
    template_sheet_name: str | None = None
    sheet_bootstrap_clear_start_row: int = 2

    def safe_summary(self) -> dict[str, object]:
        """Return settings suitable for logs or diagnostics without secrets."""
        return {
            "path": str(self.path) if self.path else None,
            "mode": self.mode,
            "write_enabled": self.write_enabled,
            "lock_dir": str(self.lock_dir) if self.lock_dir else None,
            "lock_timeout_seconds": self.lock_timeout_seconds,
            "backup_dir": str(self.backup_dir) if self.backup_dir else None,
            "backup_retention_count": self.backup_retention_count,
            "backup_retention_days": self.backup_retention_days,
            "backup_retention_max_mb": self.backup_retention_max_mb,
            "modify_password_configured": self.modify_password is not None,
            "require_operator_confirmation_for_year_sheet_bootstrap": (
                self.require_operator_confirmation_for_year_sheet_bootstrap
            ),
            "allow_system_assisted_create_year_sheet": (
                self.allow_system_assisted_create_year_sheet
            ),
            "template_sheet_name_configured": self.template_sheet_name is not None,
            "sheet_bootstrap_clear_start_row": self.sheet_bootstrap_clear_start_row,
        }


@dataclass(frozen=True, slots=True)
class TestRecordSettings:
    """Runtime settings for Test Record Word generation."""

    __test__ = False
    template_path: Path | None = None


@dataclass(frozen=True, slots=True)
class OfficialWorkspaceSettings:
    """Runtime settings for official project workspace creation."""

    local_workspace_root: Path | None = None
    template_path: Path | None = None
    public_drive_root: Path | None = None


@dataclass(frozen=True, slots=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    data_dir: Path
    projects_dir: Path
    templates_dir: Path
    database_path: Path
    log_level: str = DEFAULT_LOG_LEVEL
    contact_measurement_plan_authority_enabled: bool = True
    ltr_workbook: LtrWorkbookSettings = field(default_factory=LtrWorkbookSettings)
    test_record: TestRecordSettings = field(default_factory=TestRecordSettings)
    library_root: Path | None = None
    environment: str = "development"
    output_root: Path | None = None
    projects_directory_explicit: bool = False
    report_approver_name: str = ""
    report_approver_title: str = ""

    def output_path(self, purpose: str) -> Path:
        from backend.shared.runtime_environment import output_path
        return output_path(self.environment, purpose, root=self.output_root)

    @classmethod
    def load(cls, base_dir: Path | None = None) -> "Settings":
        """Load settings from the environment and ensure required folders exist."""
        from backend.shared.runtime_environment import runtime_environment, output_path
        environment = runtime_environment()
        root_dir = base_dir or Path(__file__).resolve().parents[2]
        local_config = _load_local_config(root_dir)
        paths_config = local_config.get("paths", {})
        raw_library = os.getenv("CONNLAB_LIBRARY_ROOT") or paths_config.get("library_root")
        library_root = Path(str(raw_library)).expanduser() if raw_library else None
        if library_root is not None:
            if not library_root.is_absolute():
                raise ValueError("Choose an absolute project library path.")
            for part in (*reversed(library_root.parents), library_root):
                if part.exists() or part.is_symlink():
                    if part.is_symlink() or getattr(part.lstat(), "st_file_attributes", 0) & 0x400:
                        raise ValueError("Choose a local project library without redirected paths.")
            library_root = library_root.resolve()
        mutable_root = library_root or root_dir
        data_default = mutable_root / ("Data" if library_root else "data")
        data_dir = _resolve_directory("CONNLAB_DATA_DIR", data_default, root_dir)
        projects_dir = _resolve_configured_directory("CONNLAB_PROJECTS_DIR", paths_config.get("projects_dir"), library_root / "Projects" if library_root else output_path(environment, "Projects"), root_dir)
        database_path = _resolve_file_path("CONNLAB_DATABASE_PATH", data_default / "connlab.sqlite3", root_dir)
        if library_root and any(not path.resolve().is_relative_to(library_root) for path in (data_dir, projects_dir, database_path)):
            raise ValueError("Data, projects and database must remain inside the selected project library.")
        if library_root:
            marker = library_root / ".connlab" / "library-format.json"
            if marker.is_file():
                try:
                    binding = json.loads(marker.read_text(encoding="utf-8"))
                except (OSError, ValueError) as error:
                    raise ValueError("The project library version binding cannot be read.") from error
                expected = {"format_version": 1, "database_relative_path": database_path.relative_to(library_root).as_posix()}
                if binding != expected:
                    raise ValueError("The project library version or database binding is incompatible.")
        admin_config = _load_admin_config(root_dir)
        workbook_config = local_config.get("ltr_workbook", {})
        admin_workbook_config = admin_config.get("ltr_workbook", {})
        test_record_config = local_config.get("test_record", {})
        report_header_config = local_config.get("report_header", {})
        workbook_settings = _load_ltr_workbook_settings(root_dir, workbook_config, admin_workbook_config)
        if environment == "release" and not workbook_settings.modify_password:
            workbook_settings = replace(workbook_settings, write_enabled=False)
        settings = cls(
            data_dir=data_dir,
            projects_dir=projects_dir,
            templates_dir=_resolve_configured_directory(
                "CONNLAB_TEMPLATES_DIR",
                paths_config.get("templates_dir"),
                mutable_root / ("Templates" if library_root else "templates"),
                root_dir,
            ),
            database_path=database_path,
            library_root=library_root,
            environment=environment,
            projects_directory_explicit=bool(paths_config.get("projects_dir") or (os.getenv("CONNLAB_PROJECTS_DIR") and os.getenv("CONNLAB_PROJECTS_DIR") != json.loads(os.getenv("CONNLAB_MANAGED_ENV_DEFAULTS", "{}" )).get("CONNLAB_PROJECTS_DIR"))),
            log_level=os.getenv("CONNLAB_LOG_LEVEL", DEFAULT_LOG_LEVEL).strip().upper()
            or DEFAULT_LOG_LEVEL,
            contact_measurement_plan_authority_enabled=(
                _contact_measurement_plan_authority_enabled(
                    os.getenv("CONNLAB_CONTACT_MEASUREMENT_PLAN_AUTHORITY_ENABLED")
                )
            ),
            ltr_workbook=workbook_settings,
            test_record=_load_test_record_settings(root_dir, test_record_config),
            report_approver_name=str(report_header_config.get("approver_name") or "").strip(),
            report_approver_title=str(report_header_config.get("approver_title") or "").strip(),
        )
        settings.ensure_directories()
        return settings

    def ensure_directories(self) -> None:
        """Create configured directories when they do not exist yet."""
        # Business outputs and read-only template locations are resolved at first use.
        for path in (self.data_dir,):
            path.mkdir(parents=True, exist_ok=True)


def _resolve_directory(env_name: str, default: Path, base_dir: Path) -> Path:
    """Resolve a configured directory from the environment or a default path."""
    raw_value = os.getenv(env_name)
    if not raw_value:
        return default

    candidate = Path(raw_value).expanduser()
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    return candidate.resolve()


def _resolve_configured_directory(
    env_name: str,
    config_value: object,
    default: Path,
    base_dir: Path,
) -> Path:
    """Resolve a directory from env, local config, or default."""
    raw_value = os.getenv(env_name)
    if raw_value is None:
        raw_value = str(config_value or "")
    if not raw_value.strip():
        return default

    candidate = Path(raw_value).expanduser()
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    return candidate.resolve()


def _resolve_file_path(env_name: str, default: Path, base_dir: Path) -> Path:
    """Resolve a configured file path from the environment or a default path."""
    raw_value = os.getenv(env_name)
    if not raw_value:
        return default

    candidate = Path(raw_value).expanduser()
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    return candidate.resolve()


def _load_local_config(base_dir: Path) -> dict:
    """Load an optional operator-managed local TOML config."""
    raw_path = os.getenv("CONNLAB_LOCAL_CONFIG_PATH")
    path = Path(raw_path).expanduser() if raw_path else base_dir / "connlab.local.toml"
    if not path.is_absolute():
        path = base_dir / path
    if not path.is_file():
        return {}
    with path.open("rb") as handle:
        return tomllib.load(handle)


def _load_admin_config(base_dir: Path) -> dict:
    """Load the administrator TOML config, bootstrapping only a missing file."""
    raw_path = os.getenv("CONNLAB_ADMIN_CONFIG_PATH")
    path = Path(raw_path).expanduser() if raw_path else base_dir / "connlab.admin.toml"
    if not path.is_absolute():
        path = base_dir / path
    try:
        path.lstat()
    except FileNotFoundError:
        from backend.shared.runtime_environment import runtime_environment
        if runtime_environment() == "release":
            return {}
        _bootstrap_admin_config(path)
    except OSError as exc:
        from backend.shared.runtime_environment import runtime_environment
        if runtime_environment() == "release":
            import logging
            logging.getLogger(__name__).warning("Administrator workbook configuration is unavailable; workbook writes require configured credentials.")
            return {}
        raise _admin_config_error(path, "inspect", exc) from exc
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except OSError as exc:
        from backend.shared.runtime_environment import runtime_environment
        if runtime_environment() == "release":
            import logging
            logging.getLogger(__name__).warning("Administrator workbook configuration is unavailable; workbook writes require configured credentials.")
            return {}
        raise _admin_config_error(path, "read", exc) from exc


def _bootstrap_admin_config(path: Path) -> None:
    """Exclusively publish a synchronized same-directory administrator config."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise _admin_config_error(path, "create parent directory for", exc) from exc

    temp_path = _write_admin_config_temp(path)
    try:
        os.link(temp_path, path)
    except FileExistsError:
        _remove_admin_config_temp(temp_path, path)
        return
    except OSError as exc:
        try:
            _remove_admin_config_temp(temp_path, path)
        except RuntimeError as cleanup_exc:
            raise _admin_config_error(
                path,
                "publish (temporary cleanup also failed) for",
                exc,
            ) from cleanup_exc
        raise _admin_config_error(path, "publish", exc) from exc
    _remove_admin_config_temp(temp_path, path)


def _write_admin_config_temp(path: Path) -> Path:
    """Create and synchronize one unique complete temporary config file."""
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            prefix=f".{path.name}.",
            suffix=".tmp",
            dir=path.parent,
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(_DEFAULT_ADMIN_CONFIG_BYTES)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        if temp_path is not None:
            try:
                temp_path.unlink()
            except FileNotFoundError:
                pass
            except OSError as cleanup_exc:
                raise _admin_config_error(
                    path,
                    "write and clean temporary file for",
                    exc,
                ) from cleanup_exc
        raise _admin_config_error(path, "write temporary file for", exc) from exc
    return temp_path


def _remove_admin_config_temp(temp_path: Path, path: Path) -> None:
    """Remove only the unique temporary file owned by this invocation."""
    try:
        temp_path.unlink()
    except FileNotFoundError:
        return
    except OSError as exc:
        raise _admin_config_error(path, "clean temporary file for", exc) from exc


def _admin_config_error(path: Path, operation: str, exc: OSError) -> RuntimeError:
    """Build a path-bearing error without including configuration content."""
    code = exc.winerror if getattr(exc, "winerror", None) is not None else exc.errno
    detail = f"OS error {code}" if code is not None else type(exc).__name__
    return RuntimeError(
        f"Unable to {operation} administrator config at '{path}' ({detail})."
    )


def _load_ltr_workbook_settings(
    base_dir: Path,
    config: dict,
    admin_config: dict,
) -> LtrWorkbookSettings:
    """Load optional LTR workbook settings from local config and env overrides."""
    return LtrWorkbookSettings(
        path=_optional_path(
            os.getenv("CONNLAB_LTR_WORKBOOK_PATH", str(config.get("path", ""))),
            base_dir,
        ),
        mode=os.getenv("CONNLAB_LTR_WORKBOOK_MODE", str(config.get("mode", "local_only"))),
        write_enabled=_bool_setting(
            os.getenv("CONNLAB_LTR_WORKBOOK_WRITE_ENABLED"),
            bool(config.get("write_enabled", False)),
        ),
        lock_dir=_optional_path(
            os.getenv("CONNLAB_LTR_WORKBOOK_LOCK_DIR", str(config.get("lock_dir", ""))),
            base_dir,
        ),
        lock_timeout_seconds=_positive_int_setting(
            "lock_timeout_seconds",
            os.getenv(
                "CONNLAB_LTR_WORKBOOK_LOCK_TIMEOUT_SECONDS",
                str(config.get("lock_timeout_seconds", 120)),
            ),
        ),
        backup_dir=_optional_path(
            os.getenv("CONNLAB_LTR_WORKBOOK_BACKUP_DIR", str(config.get("backup_dir", ""))),
            base_dir,
        ),
        backup_retention_count=_positive_int_setting(
            "backup_retention_count",
            os.getenv(
                "CONNLAB_LTR_WORKBOOK_BACKUP_RETENTION_COUNT",
                str(config.get("backup_retention_count", 30)),
            ),
        ),
        backup_retention_days=_positive_int_setting(
            "backup_retention_days",
            os.getenv(
                "CONNLAB_LTR_WORKBOOK_BACKUP_RETENTION_DAYS",
                str(config.get("backup_retention_days", 30)),
            ),
        ),
        backup_retention_max_mb=_positive_int_setting(
            "backup_retention_max_mb",
            os.getenv(
                "CONNLAB_LTR_WORKBOOK_BACKUP_RETENTION_MAX_MB",
                str(config.get("backup_retention_max_mb", 500)),
            ),
        ),
        modify_password=_optional_secret(
            os.environ["CONNLAB_LTR_WORKBOOK_PASSWORD"]
            if "CONNLAB_LTR_WORKBOOK_PASSWORD" in os.environ
            else str(admin_config.get("modify_password", ""))
        ),
        require_operator_confirmation_for_year_sheet_bootstrap=_bool_setting(
            os.getenv("CONNLAB_LTR_WORKBOOK_REQUIRE_BOOTSTRAP_CONFIRMATION"),
            bool(config.get("require_operator_confirmation_for_year_sheet_bootstrap", True)),
        ),
        allow_system_assisted_create_year_sheet=_bool_setting(
            os.getenv("CONNLAB_LTR_WORKBOOK_ALLOW_CREATE_YEAR_SHEET"),
            bool(config.get("allow_system_assisted_create_year_sheet", False)),
        ),
        template_sheet_name=_optional_secret(str(config.get("template_sheet_name", ""))),
        sheet_bootstrap_clear_start_row=_positive_int_setting(
            "sheet_bootstrap_clear_start_row",
            str(config.get("sheet_bootstrap_clear_start_row", 2)),
        ),
    )


def _load_test_record_settings(base_dir: Path, config: dict) -> TestRecordSettings:
    """Load optional Test Record generation settings."""
    raw_path = os.getenv(
        "CONNLAB_TEST_RECORD_TEMPLATE_PATH",
        str(config.get("template_path", "")),
    )
    return TestRecordSettings(
        template_path=_optional_path(raw_path, base_dir),
    )


def _optional_path(value: str, base_dir: Path) -> Path | None:
    """Resolve an optional path string."""
    if not value.strip():
        return None
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = base_dir / path
    return path.resolve()


def _optional_secret(value: str) -> str | None:
    """Return a non-empty secret-like string without logging it."""
    stripped = value.strip()
    return stripped or None


def _bool_setting(raw_value: str | None, default: bool) -> bool:
    """Parse a boolean config value."""
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}


def _contact_measurement_plan_authority_enabled(raw_value: str | None) -> bool:
    """Parse the task-scoped rollback flag without widening shared config semantics."""
    value = (raw_value or "").strip().lower()
    if not value:
        return True
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError("CONNLAB_CONTACT_MEASUREMENT_PLAN_AUTHORITY_ENABLED is invalid.")


def _positive_int_setting(name: str, raw_value: str) -> int:
    """Parse a positive integer local setting."""
    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer.") from exc
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer.")
    return value
