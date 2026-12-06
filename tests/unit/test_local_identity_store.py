import sqlite3
import pytest
from concurrent.futures import ThreadPoolExecutor
from backend.application.local_identity_service import LocalIdentityService
from backend.domain.local_identity import LocalProfile
from backend.infrastructure.storage.local_identity_store import LocalIdentityStore, LocalProfileStore


def test_persisted_credentials_and_sessions_do_not_store_plain_secrets(tmp_path):
    path = tmp_path / 'identity.sqlite3'
    service = LocalIdentityService(LocalIdentityStore(path))
    result = service.register('alice', 'Alice', 'secret password 123')
    with sqlite3.connect(path) as connection:
        salt, password_hash = connection.execute('SELECT salt, password_hash FROM users').fetchone()
        digest = connection.execute('SELECT digest FROM sessions').fetchone()[0]
    assert len(salt) >= 16 and len(password_hash) == 32
    assert password_hash != b'secret password 123'
    assert digest != result.token
    assert b'secret password 123' not in path.read_bytes()
    assert result.token.encode() not in path.read_bytes()


def test_attempt_reservations_are_atomic_and_globally_bounded(tmp_path):
    store = LocalIdentityStore(tmp_path / 'identity.sqlite3')
    with ThreadPoolExecutor(max_workers=10) as executor:
        same = list(executor.map(lambda _: store.reserve_attempt('alice', 1000), range(10)))
    assert sum(same) == 5
    store.clear_attempts('alice')
    assert sum(store.reserve_attempt(f'user{index}', 1000) for index in range(100)) == 35
    assert store.reserve_attempt('alice', 1901)


def test_unowned_or_incompatible_database_is_rejected_without_modifying_it(tmp_path):
    path = tmp_path / 'identity.sqlite3'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE users (legacy_name TEXT)')
        connection.execute("INSERT INTO users VALUES ('Preserve this data')")
    original = path.read_bytes()
    with pytest.raises(RuntimeError, match='unsupported schema'):
        LocalIdentityStore(path)
    assert path.read_bytes() == original
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [('users',)]


def test_owned_version_with_missing_unique_constraint_is_rejected_unchanged(tmp_path):
    path = tmp_path / 'identity.sqlite3'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE users (user_id TEXT PRIMARY KEY, username TEXT NOT NULL, display_name TEXT NOT NULL, salt BLOB NOT NULL, password_hash BLOB NOT NULL)')
        connection.execute('CREATE TABLE sessions (digest TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(user_id), expires REAL NOT NULL)')
        connection.execute('CREATE TABLE attempts (key TEXT PRIMARY KEY, started REAL NOT NULL, count INTEGER NOT NULL)')
        connection.execute('PRAGMA user_version=1')
    original = path.read_bytes()
    with pytest.raises(RuntimeError, match='unsupported schema'):
        LocalIdentityStore(path)
    assert path.read_bytes() == original


@pytest.mark.parametrize(('version', 'sql'), [
    (0, 'CREATE TABLE sqliteNotes (value TEXT)'),
    (1, 'CREATE TABLE unrelated (value TEXT)'),
    (1, 'CREATE TABLE profile (id INTEGER PRIMARY KEY, display_name TEXT NOT NULL)'),
    (1, '''CREATE TABLE profile (
        id INTEGER PRIMARY KEY CHECK(id=1),
        display_name TEXT NOT NULL CHECK(length(trim(display_name)) BETWEEN 1 AND 80),
        extra TEXT GENERATED ALWAYS AS (display_name) VIRTUAL
    )'''),
])
def test_profile_store_rejects_incompatible_owned_or_foreign_schema_without_mutation(tmp_path, version, sql):
    path = tmp_path / 'profile.sqlite3'
    with sqlite3.connect(path) as connection:
        connection.execute(sql)
        connection.execute(f'PRAGMA user_version={version}')
    original = path.read_bytes()
    with pytest.raises(RuntimeError):
        LocalProfileStore(path)
    assert path.read_bytes() == original


def test_profile_store_upgrades_an_existing_name_and_reopens_the_saved_title(tmp_path):
    path = tmp_path / 'profile.sqlite3'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE profile (id INTEGER PRIMARY KEY CHECK(id=1), display_name TEXT NOT NULL CHECK(length(trim(display_name)) BETWEEN 1 AND 80))')
        connection.execute('INSERT INTO profile VALUES (1, ?)', ('现有姓名',))
        connection.execute('PRAGMA user_version=1')
    with ThreadPoolExecutor(max_workers=2) as workers:
        profiles = list(workers.map(lambda _: LocalProfileStore(path).profile(), range(2)))
    assert profiles == [LocalProfile('现有姓名', 'Lab Test Engineer')] * 2
    store = LocalProfileStore(path)
    assert store.save_profile('现有姓名', 'Lab Test Technician') == LocalProfile('现有姓名', 'Lab Test Technician')
    assert LocalProfileStore(path).profile() == LocalProfile('现有姓名', 'Lab Test Technician')


def test_profile_store_rejects_version_two_without_the_title_constraint(tmp_path):
    path = tmp_path / 'profile.sqlite3'
    with sqlite3.connect(path) as connection:
        connection.execute("""CREATE TABLE profile (
            id INTEGER PRIMARY KEY CHECK(id=1),
            display_name TEXT NOT NULL CHECK(length(trim(display_name)) BETWEEN 1 AND 80),
            prepared_title TEXT NOT NULL DEFAULT 'Lab Test Engineer'
        )""")
        connection.execute('PRAGMA user_version=2')
    original = path.read_bytes()
    with pytest.raises(RuntimeError):
        LocalProfileStore(path)
    assert path.read_bytes() == original
