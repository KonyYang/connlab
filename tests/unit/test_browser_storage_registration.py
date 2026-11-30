import os
from pathlib import Path

import pytest

from backend.desktop.browser_storage import register_browser_storage, uses_legacy_defaults
from backend.domain import ExternalResource, ExternalResourceType as Kind
from backend.infrastructure.storage.database import create_database_engine, create_session_factory, init_db
from backend.infrastructure.storage.repositories.external_resources import ExternalResourceRepository
from backend.infrastructure.storage.repositories.material_receipt import MaterialReceiptRepository
from backend.shared.config import Settings


@pytest.fixture
def install(tmp_path):
    settings = Settings(data_dir=tmp_path / "internal", database_path=tmp_path / "db.sqlite3",
                        projects_dir=tmp_path / "legacy/projects", templates_dir=tmp_path / "legacy/template",
                        environment="release", output_root=tmp_path / "legacy")
    engine = create_database_engine(settings)
    init_db(engine)
    try:
        yield settings, create_session_factory(engine)
    finally:
        engine.dispose()


def test_first_use_pins_all_four_paths_even_after_moving_program(tmp_path, install):
    settings, sessions = install
    root = tmp_path / "first/ConnLabFiles"
    result = register_browser_storage(settings, sessions, root, {})
    assert result.warnings == []
    assert result.common_root == root
    assert set(result.locations) == {"Projects", "TemporaryProjects", "Template", "Library"}
    assert all(path == root / purpose and path.is_dir() for purpose, path in result.locations.items())
    another = tmp_path / "second/ConnLabFiles"
    original = result.locations["Library"]
    original.rmdir()
    result = register_browser_storage(settings, sessions, another, {})
    assert result.locations["Library"] == original and not original.exists()
    assert any(str(original) in warning for warning in result.warnings)
    assert not another.exists()


def test_partial_install_keeps_offline_registration_and_template_override(tmp_path, install):
    settings, sessions = install
    old_template = tmp_path / "approved"
    old_template.mkdir()
    offline = tmp_path / "offline/projects"
    with sessions.begin() as session:
        ExternalResourceRepository(session).upsert(ExternalResource("keep-id", Kind.PROJECT_OUTPUT_ROOT, offline))
    result = register_browser_storage(settings, sessions, tmp_path / "ConnLabFiles", {"Template": old_template})
    assert result.locations["Projects"] == offline
    assert result.locations["Template"] == old_template
    assert result.common_root is None and not offline.exists()
    with sessions() as session:
        assert ExternalResourceRepository(session).get_by_type(Kind.PROJECT_OUTPUT_ROOT).resource_id == "keep-id"
        assert Path(MaterialReceiptRepository(session).settings()["root_path"]) == result.locations["Library"]



def test_upgrade_reuses_populated_previous_defaults_only_for_unregistered_paths(tmp_path, install):
    settings, sessions = install
    legacy = {"Projects": settings.projects_dir, "Library": settings.output_path("Materials"),
              "TemporaryProjects": settings.output_path("TemporaryMaterials")}
    for path in legacy.values():
        path.mkdir(parents=True)
        (path / "sentinel").write_bytes(b"keep")
    settings.templates_dir.mkdir(parents=True)
    root = tmp_path / "ConnLabFiles"
    result = register_browser_storage(settings, sessions, root, {}, upgrading=True)
    assert result.locations == {**legacy, "Template": root / "Template"}
    assert result.warnings == []
    assert all((p / "sentinel").read_bytes() == b"keep" for p in legacy.values())


def test_fresh_install_ignores_unrelated_old_default(tmp_path, install):
    settings, sessions = install
    settings.projects_dir.mkdir(parents=True)
    (settings.projects_dir / "sentinel").write_bytes(b"other installation")
    root = tmp_path / "ConnLabFiles"
    result = register_browser_storage(settings, sessions, root, {})
    assert result.locations["Projects"] == root / "Projects"
    assert (settings.projects_dir / "sentinel").read_bytes() == b"other installation"



def test_interrupted_fresh_setup_cannot_adopt_unrelated_legacy_paths_on_retry(tmp_path):
    data = tmp_path / "data"
    settings = Settings(data_dir=data, database_path=data / "fresh.sqlite3", projects_dir=tmp_path / "old",
                        templates_dir=tmp_path / "legacy-template", environment="release")
    data.mkdir()
    assert not uses_legacy_defaults(settings)
    # The previous launch created the database schema before failing to create the requested folders.
    settings.database_path.touch()
    assert not uses_legacy_defaults(settings)
    from dataclasses import replace
    old_database = data / "previous.sqlite3"
    old_database.touch()
    assert uses_legacy_defaults(replace(settings, database_path=old_database))



@pytest.mark.skipif(os.name != "nt", reason="The browser launcher uses Windows drive roots.")
def test_browser_startup_seeds_managed_forms_despite_obsolete_individual_paths(tmp_path, install, monkeypatch):
    from dataclasses import replace
    from types import SimpleNamespace
    from docx import Document
    from backend.api import dependencies
    from backend.desktop import packaged_server
    from backend.shared.config import TestRecordSettings
    from tests.unit.test_browser_template_seed import make_bundle

    settings, sessions = install
    word = tmp_path / "obsolete-test-record.docx"
    Document().save(word)
    external_bytes = word.read_bytes()
    settings = replace(settings, test_record=TestRecordSettings(template_path=word))
    root = tmp_path / "ConnLabFiles"
    register_browser_storage(settings, sessions, root, {})
    missing_ir = tmp_path / "obsolete-ir.xlsx"
    with sessions.begin() as session:
        ExternalResourceRepository(session).upsert(ExternalResource("ir", Kind.IR_DWV_RECORD_TEMPLATE, missing_ir))

    manifest, bundle = make_bundle(tmp_path)
    bundle.rename(tmp_path / "browser_templates.zip")
    paths = SimpleNamespace(app_root=tmp_path, logs_dir=tmp_path)
    app = SimpleNamespace(state=SimpleNamespace(runtime_binding=SimpleNamespace()))
    monkeypatch.setattr(packaged_server, "prepare_packaged_runtime_environment", lambda *args, **kwargs: None)
    monkeypatch.setenv("CONNLAB_LOCAL_CONFIG_PATH", str(tmp_path / "connlab.local.toml"))
    monkeypatch.setattr(packaged_server, "configure_packaged_logging", lambda **kwargs: None)
    monkeypatch.setattr(packaged_server, "create_packaged_server_app", lambda paths: app)
    monkeypatch.setattr(packaged_server, "_apply_browser_storage_paths", lambda *args: None)
    monkeypatch.setattr(dependencies, "get_settings", lambda: settings)
    monkeypatch.setattr(dependencies, "get_session_factory", lambda: sessions)

    packaged_server._initialize_browser_app(paths, tmp_path / "ConnLab.exe")
    storage = app.state.runtime_binding.browser_storage
    assert storage.warnings == []
    for purpose in ("test_record", "ir_dwv"):
        assert (root / "Template" / manifest["files"][purpose]["name"]).is_file()
    assert word.read_bytes() == external_bytes
    assert not missing_ir.exists()
    with sessions() as session:
        assert ExternalResourceRepository(session).get_by_type(Kind.IR_DWV_RECORD_TEMPLATE).path == missing_ir


def test_operator_template_junction_remains_unavailable_even_if_settings_resolved_it(tmp_path, install, monkeypatch):
    import os
    import subprocess
    from dataclasses import replace
    from backend.desktop.packaged_server import _browser_storage_overrides

    if os.name != "nt":
        pytest.skip("Windows junction")
    settings, sessions = install
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "field-template"
    sentinel.write_bytes(b"preserve")
    link = tmp_path / "linked-template"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True)
    try:
        config = tmp_path / "connlab.local.toml"
        config.write_text('[paths]\ntemplates_dir = "' + link.as_posix() + '"\n', encoding="utf-8")
        monkeypatch.setenv("CONNLAB_LOCAL_CONFIG_PATH", str(config))
        monkeypatch.setenv("CONNLAB_TEMPLATES_DIR", str(link))
        overrides = _browser_storage_overrides(replace(settings, templates_dir=link.resolve()))
        storage = register_browser_storage(settings, sessions, tmp_path / "ConnLabFiles", overrides)
        assert storage.locations["Template"] == link
        assert "Template" in storage.unavailable
        assert any(str(link) in warning for warning in storage.warnings)
        assert list(outside.iterdir()) == [sentinel] and sentinel.read_bytes() == b"preserve"
    finally:
        link.rmdir()
